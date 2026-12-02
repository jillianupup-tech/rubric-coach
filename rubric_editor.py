"""Lossless rubric editor conversion and conservative import of common rubric tables."""
import math
import re
from grading_core import parse_rubric


class RubricError(ValueError):
    pass


def clean_text(value, label, limit=8000):
    if not isinstance(value,str) or len(value)>limit:
        raise RubricError(f'{label} must be text of at most {limit:,} characters.')
    return value.strip()


def editor_to_text(editor):
    if not isinstance(editor,dict):
        raise RubricError('Add your rubric criteria in the table.')
    notes=clean_text(editor.get('notes',''),'General guidance')
    criteria=editor.get('criteria')
    if not isinstance(criteria,list) or not 1<=len(criteria)<=8:
        raise RubricError('Use 1 to 8 rubric criteria.')
    if any(line.lstrip().startswith('##') for line in notes.splitlines()):
        raise RubricError('Use the criterion name field to add a criterion.')
    blocks=[notes] if notes else []
    for i,c in enumerate(criteria,1):
        if not isinstance(c,dict):
            raise RubricError('Invalid criterion row.')
        name=clean_text(c.get('name',''),f'Criterion {i} name',160)
        if not name or any(x in name for x in ('\n','\r','|')) or name.startswith('#'):
            raise RubricError(f'Give criterion {i} a name on a single line.')
        levels=c.get('levels')
        if not isinstance(levels,list) or not 2<=len(levels)<=41:
            raise RubricError(f'{name}: use 2 to 41 score levels.')
        guidance=clean_text(c.get('guidance',''),f'{name} guidance')
        rows=[]
        for level in levels:
            if not isinstance(level,dict):
                raise RubricError(f'{name}: invalid score level.')
            score=level.get('score')
            if type(score) not in (int,float) or not math.isfinite(score) or score<0 or abs(score-round(score,6))>1e-9:
                raise RubricError(f'{name}: points must be nonnegative numbers with at most six decimal places.')
            description=clean_text(level.get('description',''),f'{name} score description')
            if not description and not guidance:
                raise RubricError(f'{name}: describe what earns {score:g} points, or provide shared scoring guidance.')
            rows.append((score,description))
        if len({score for score,_ in rows})!=len(rows):
            raise RubricError(f'{name}: each score level needs a different point value.')
        rows.sort()
        descriptions=[guidance] if guidance else []
        descriptions += [f'{score:g}: {description}' for score,description in rows if description]
        if any(line.lstrip().startswith('##') for line in '\n'.join(descriptions).splitlines()):
            raise RubricError(f'{name}: add criteria with the Add criterion button, not inside a description.')
        blocks.append('## '+name+' | '+', '.join(f'{score:g}' for score,_ in rows)+'\n'+'\n'.join(descriptions))
    text='\n\n'.join(blocks)
    parsed=parse_rubric(text)
    if parsed['errors']:
        raise RubricError(' '.join(parsed['errors']))
    return text


def text_to_editor(text):
    parsed=parse_rubric(text)
    if parsed['errors']:
        raise RubricError(' '.join(parsed['errors']))
    # Keep original criterion instructions verbatim; do not infer how prose maps to score bands.
    return {'notes':parsed['notes'], 'criteria':[{'name':c['name'],'guidance':c['description'],
                'levels':[{'score':score,'description':''} for score in c['allowed']]} for c in parsed['criteria']]}


def score_label(text):
    text=str(text).strip()
    found=re.fullmatch(r'(?:[A-Za-z ]+\s*\()?\s*(\d+(?:\.\d+)?)\s*(?:points?|pts?)?\)?',text,re.I)
    return float(found.group(1)) if found else None


def import_rubric(text,tables=None):
    """Recognize explicit score tables. Ambiguous prose stays available for manual editing."""
    text=clean_text(text,'Imported rubric',12000)
    parsed=parse_rubric(text)
    if not parsed['errors']:
        return {'editor':text_to_editor(text),'message':'Original rubric instructions and allowed scores preserved. Review each criterion before publishing.'}
    candidates=list(tables or [])
    lines=[line.strip() for line in text.splitlines() if '|' in line or '\t' in line]
    if lines:
        candidates.append([[c.strip() for c in re.split(r'\t|\|',line.strip('|'))] for line in lines if not re.fullmatch(r'[\s|:\-]+',line)])
    for table in candidates:
        if not isinstance(table,list) or len(table)<2 or not all(isinstance(row,list) for row in table):
            continue
        header=[str(x).strip() for x in table[0]]
        if len(header)<2 or not re.search(r'criterion|criteria|dimension|category|评分项|评价维度|标准',header[0],re.I):
            continue
        normalized=lambda line: re.sub(r'\s*[|\t]\s*','|',line.strip().strip('|'))
        table_lines={normalized(' | '.join(str(cell).strip() for cell in row)) for row in table}
        notes='\n'.join(line for line in text.splitlines() if normalized(line) not in table_lines).strip()
        rows=[]
        # Matrix: Criterion | Excellent (4) | Developing (2) | Missing (0)
        points=[score_label(label) for label in header[1:]]
        if all(p is not None for p in points) and len(points)>=2:
            for row in table[1:]:
                if len(row)!=len(header) or not str(row[0]).strip():
                    break
                rows.append({'name':str(row[0]).strip(),'guidance':'',
                             'levels':[{'score':p,'description':str(d).strip()} for p,d in zip(points,row[1:])]})
            else:
                editor={'notes':notes,'criteria':rows}
                editor_to_text(editor)
                return {'editor':editor,'message':'Explicit score columns imported. Review the text and point values before publishing.'}
        # Long table: Criterion | Points | Description. Blank criterion cells inherit the previous row.
        if len(header)==3 and re.search(r'score|points|分值|分数',header[1],re.I) and re.search(r'description|standard|guidance|描述|标准',header[2],re.I):
            groups={};current=None
            for row in table[1:]:
                if len(row)!=3:
                    break
                current=str(row[0]).strip() or current
                score=score_label(row[1])
                if not current or score is None:
                    break
                groups.setdefault(current,[]).append({'score':score,'description':str(row[2]).strip()})
            else:
                editor={'notes':notes,'criteria':[{'name':k,'guidance':'','levels':v} for k,v in groups.items()]}
                editor_to_text(editor)
                return {'editor':editor,'message':'Explicit point values and descriptions imported. Review each criterion before publishing.'}
    raise RubricError('The score levels could not be identified reliably. Your imported text is kept below. Copy its criteria into the table, or use a table with Criterion and explicit point-value columns. No scoring rules were guessed.')
