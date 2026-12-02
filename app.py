"""Rubric Coach dashboard. Local, persistent, two-role course prototype."""
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from datetime import datetime, timezone, timedelta
from contextlib import contextmanager
import base64
import csv
import hashlib
import hmac
import io
import json
import math
import os
import secrets
import sys
import sqlite3
import tempfile
import threading
import time
from urllib.parse import urlparse

from grading_core import parse_rubric, grade_answer, quote_found, MAX_ANSWER_CHARS, run_records
from examples import EXAMPLES
from rubric_editor import editor_to_text, text_to_editor, import_rubric, RubricError

ROOT = Path(__file__).resolve().parent
DB_PATH = Path(os.environ.get('RUBRIC_DB_PATH', str(ROOT / 'data' / 'rubric-coach.sqlite3')))
SESSIONS = {}
SESSION_LOCK = threading.Lock()
AI_LOCK = threading.Lock()
AI_USAGE = {'day': '', 'count': 0}
LOGIN_ATTEMPTS = {}
PASSWORD = os.environ.get('DEMO_PASSWORD', 'learn-together')


def now():
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def connect():
    db = sqlite3.connect(DB_PATH, timeout=15)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys=ON')
    try:
        with db:
            yield db
    finally:
        db.close()


def password_hash(value, salt):
    return hashlib.scrypt(value.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1).hex()


def require(condition, message, status=400):
    if not condition:
        raise Problem(status, message)


class Problem(Exception):
    def __init__(self, status, message):
        self.status, self.message = status, message


def text_field(data, key, limit, required=True):
    value = data.get(key, '')
    require(isinstance(value, str), f'{key} must be text.')
    value = value.strip()
    require(not required or bool(value), f'Please fill in {key.replace("_", " ")}.')
    require(len(value) <= limit, f'{key.replace("_", " ")} must be at most {limit:,} characters.')
    return value


def init_db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with connect() as db:
        db.executescript('''
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT UNIQUE NOT NULL,
            role TEXT NOT NULL, salt TEXT NOT NULL, password TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS assignments (
            id INTEGER PRIMARY KEY, title TEXT NOT NULL, task TEXT NOT NULL, rubric TEXT NOT NULL,
            due TEXT NOT NULL, created TEXT NOT NULL, teacher_id INTEGER NOT NULL REFERENCES users(id));
        CREATE TABLE IF NOT EXISTS submissions (
            id INTEGER PRIMARY KEY, assignment_id INTEGER NOT NULL REFERENCES assignments(id),
            student_id INTEGER NOT NULL REFERENCES users(id), attempt INTEGER NOT NULL,
            answer TEXT NOT NULL, reflection TEXT NOT NULL, created TEXT NOT NULL,
            draft TEXT, review TEXT, published TEXT,
            UNIQUE(assignment_id, student_id, attempt));
        CREATE TABLE IF NOT EXISTS review_history (
            id INTEGER PRIMARY KEY, submission_id INTEGER NOT NULL REFERENCES submissions(id),
            version INTEGER NOT NULL, review TEXT NOT NULL, reason TEXT NOT NULL,
            changed_by INTEGER NOT NULL REFERENCES users(id), changed_at TEXT NOT NULL,
            UNIQUE(submission_id,version));
        CREATE TABLE IF NOT EXISTS activity (
            id INTEGER PRIMARY KEY, actor INTEGER REFERENCES users(id), kind TEXT NOT NULL,
            assignment_id INTEGER REFERENCES assignments(id), created TEXT NOT NULL);
        ''')
        # Add a published baseline for older databases without modifying any grades.
        db.execute('''INSERT OR IGNORE INTO review_history(submission_id,version,review,reason,changed_by,changed_at)
            SELECT s.id,1,s.review,'Initial publication',a.teacher_id,s.published
            FROM submissions s JOIN assignments a ON a.id=s.assignment_id
            WHERE s.published IS NOT NULL AND NOT EXISTS
                (SELECT 1 FROM review_history h WHERE h.submission_id=s.id)''')
        if db.execute('SELECT count(*) FROM users').fetchone()[0]:
            return
        for uid, name, email, role in [
            (1, 'Zijia Luo', 'teacher@rubric.local', 'teacher'),
            (2, 'Maya Chen', 'maya@rubric.local', 'student'),
            (3, 'Leo Martinez', 'leo@rubric.local', 'student'),
            (4, 'Ava Wilson', 'ava@rubric.local', 'student'),
            (5, 'Noah Kim', 'noah@rubric.local', 'student')]:
            salt = secrets.token_hex(16)
            db.execute('INSERT INTO users VALUES (?,?,?,?,?,?)', (uid, name, email, role, salt, password_hash(PASSWORD, salt)))
        ex = next(iter(EXAMPLES.values()))
        due = (datetime.now(timezone.utc) + timedelta(days=7)).date().isoformat()
        db.execute('INSERT INTO assignments VALUES (1,?,?,?,?,?,1)', ('Budget-to-actual analysis', ex['task'], ex['rubric'], due, now()))
        db.execute('INSERT INTO submissions VALUES (1,1,2,1,?,?,?,NULL,NULL,NULL)', (ex['answers']['Flawed answer'], '', now()))
        feedback = [
            {'criterion':'c1','score':1.5,'feedback':'Budgeted profit and the revenue variance are correct. Actual profit is $15,000, not $25,000; check the expense variance and profit shortfall.', 'evidence':'actual profit was $25,000', 'task':'Recalculate actual profit, the expense variance, and the total profit shortfall.'},
            {'criterion':'c2','score':1,'feedback':'You identify lower revenue, but also explain how higher expenses affect profit.', 'evidence':'Revenue was $10,000 below budget.', 'task':'Explain how both revenue and expenses contributed to the profit shortfall.'},
            {'criterion':'c3','score':0,'feedback':'The figures do not establish why revenue fell. Avoid presenting an assumed cause as a fact.', 'evidence':'Revenue fell because the sales team was lazy.', 'task':'Replace the unsupported claim with a possible cause and state what is unknown.'},
            {'criterion':'c4','score':1,'feedback':'Checking the finances is a starting point. Specify the information you would compare.', 'evidence':'The company should check its finances.', 'task':'Name the sales or expense data you would examine and what it would help explain.'}
        ]
        review = {'criteria':feedback, 'overall':'You have a useful starting point. Focus on accurate calculations and separating evidence from assumptions.', 'resolutions':{}, 'source':'Illustrative teacher feedback — seeded demo', 'updated':now()}
        db.execute('UPDATE submissions SET review=?,published=? WHERE id=1', (json.dumps(review), now()))
        db.execute('INSERT INTO submissions VALUES (2,1,3,1,?,?,?,NULL,NULL,NULL)', (ex['answers']['Complete answer'], '', now()))
        db.execute('INSERT INTO submissions VALUES (3,1,4,1,?,?,?,NULL,?,?)', (ex['answers']['Flawed answer'], '', now(), json.dumps(review), now()))
        db.execute('INSERT INTO submissions VALUES (4,1,4,2,?,?,?,NULL,NULL,NULL)', (ex['answers']['Complete answer'], 'I recalculated actual profit and replaced the unsupported claim with a possibility. I added a comparison of sales volumes and prices.', now()))
        db.execute('INSERT INTO activity(actor,kind,assignment_id,created) VALUES (1,?,?,?)', ('Demo classroom created',1,now()))
        for submission in db.execute('SELECT id,review,published FROM submissions WHERE published IS NOT NULL').fetchall():
            db.execute('INSERT INTO review_history(submission_id,version,review,reason,changed_by,changed_at) VALUES (?,1,?,?,1,?)',
                       (submission['id'],submission['review'],'Initial publication',submission['published']))


def assignment_record(row):
    item = dict(row)
    rubric = parse_rubric(item['rubric'])
    item['criteria'] = rubric['criteria']
    item['rubric_notes'] = rubric['notes']
    item['max_total'] = sum(c['max'] for c in rubric['criteria'])
    return item


def submission_record(row, teacher):
    item = dict(row)
    for key in ('draft', 'review'):
        item[key] = json.loads(item[key]) if item[key] else None
    if not teacher:
        item.pop('draft', None)
        if not item['published']:
            item['review'] = None
    item['total'] = sum(c['score'] for c in item['review']['criteria']) if item['review'] and item['published'] else None
    return item


def state(user):
    teacher = user['role'] == 'teacher'
    with connect() as db:
        assignments = [assignment_record(a) for a in db.execute('SELECT * FROM assignments ORDER BY id DESC')]
        sql = 'SELECT s.*, u.name AS student_name FROM submissions s JOIN users u ON u.id=s.student_id'
        rows = db.execute(sql + (' ORDER BY s.id' if teacher else ' WHERE s.student_id=? ORDER BY s.id'), () if teacher else (user['id'],))
        submissions = [submission_record(r, teacher) for r in rows]
        for item in submissions:
            item['history'] = []
            if item['published']:
                for h in db.execute('SELECT h.*,u.name AS teacher_name FROM review_history h JOIN users u ON u.id=h.changed_by WHERE submission_id=? ORDER BY version DESC',(item['id'],)):
                    record=dict(h)
                    record['review']=json.loads(record['review'])
                    record['total']=sum(c['score'] for c in record['review']['criteria'])
                    item['history'].append(record)
            later=db.execute('SELECT 1 FROM submissions WHERE assignment_id=? AND student_id=? AND attempt>?',(item['assignment_id'],item['student_id'],item['attempt'])).fetchone()
            item['revision_tasks_locked']=bool(later)
        roster = [dict(u) for u in db.execute("SELECT id,name,email FROM users WHERE role='student' ORDER BY name")] if teacher else []
    return {'user':user, 'assignments':assignments, 'submissions':submissions, 'roster':roster,
            'ai_available':bool(os.environ.get('OPENAI_API_KEY')), 'demo':True,
            'templates':assignment_templates() if teacher else []}


def assignment_templates():
    return [{'id':str(i), 'title':title, 'subject':subject, 'task':example['task'], 'rubric':example['rubric'], 'editor':text_to_editor(example['rubric'])}
            for i, ((_, example), title, subject) in enumerate(zip(EXAMPLES.items(),
                ['Budget-to-actual analysis', 'Why does ice float?'], ['Business', 'Science']))]


def request_origin_allowed(origin, host):
    """A configured public URL is the trusted browser origin behind an HTTPS proxy."""
    if not origin:
        return True
    public = os.environ.get('PUBLIC_ORIGIN', '').strip().rstrip('/')
    return origin == (public or 'http://' + host)


def session_cookie(token, max_age):
    secure = '; Secure' if os.environ.get('PUBLIC_ORIGIN', '').strip().startswith('https://') else ''
    return f'rc_session={token}; HttpOnly; SameSite=Strict; Path=/; Max-Age={max_age}{secure}'


def get_submission(db, sid):
    row = db.execute('SELECT s.*, a.task, a.rubric FROM submissions s JOIN assignments a ON a.id=s.assignment_id WHERE s.id=?', (sid,)).fetchone()
    require(row is not None, 'Submission not found.', 404)
    return row


def validate_review(data, row, db, publish, enforce_tasks=True):
    criteria = parse_rubric(row['rubric'])['criteria']
    given = data.get('criteria')
    require(isinstance(given, list) and len(given) == len(criteria), 'Review every rubric criterion.')
    require(all(isinstance(x, dict) for x in given), 'Invalid review.')
    require([x.get('criterion') for x in given] == [c['id'] for c in criteria], 'Rubric criteria do not match.')
    cleaned = []
    for c, entry in zip(criteria, given):
        score = entry.get('score')
        require((not publish and score is None) or (type(score) in (int,float) and math.isfinite(score) and score in c['allowed']), f'Choose an allowed score for {c["name"]}.')
        feedback = text_field(entry, 'feedback', 3000, publish)
        evidence = text_field(entry, 'evidence', 2000, False)
        task = text_field(entry, 'task', 1500, False)
        require(len(evidence.split()) <= 30, f'{c["name"]}: keep evidence to 30 words or fewer.')
        require(not publish or score == min(c['allowed']) or bool(evidence), f'{c["name"]}: add a supporting quote for a score above the minimum.')
        require(not evidence or quote_found(evidence, row['answer']), f'{c["name"]}: evidence must be copied from this submission.')
        require(not publish or not enforce_tasks or score == c['max'] or bool(task), f'{c["name"]}: add an actionable revision task for this score.')
        cleaned.append({'criterion':c['id'], 'score':score, 'feedback':feedback, 'evidence':evidence, 'task':task})
    resolutions = data.get('resolutions', {})
    require(isinstance(resolutions, dict), 'Invalid revision checks.')
    allowed = {'resolved','partial','unresolved'}
    expected = []
    if row['attempt'] == 2:
        old = db.execute('SELECT review FROM submissions WHERE assignment_id=? AND student_id=? AND attempt=1 AND published IS NOT NULL', (row['assignment_id'],row['student_id'])).fetchone()
        require(old is not None, 'The first review is missing.',409)
        expected = [c['criterion'] for c in json.loads(old['review'])['criteria'] if c['task']]
    require(set(resolutions) == set(expected) and all(v in (allowed if publish else allowed | {''}) for v in resolutions.values()), 'Check each previous revision task before saving.')
    return {'criteria':cleaned, 'overall':text_field(data,'overall',4000,False), 'resolutions':resolutions, 'source':'Teacher reviewed', 'updated':now()}


def rubric_input(data):
    if 'editor' in data:
        return editor_to_text(data['editor'])
    return text_field(data,'rubric',8000)


def mutate(path, data, user):
    if path == '/api/import-rubric':
        require(user['role'] == 'teacher', 'Teacher access required.',403)
        return import_rubric(text_field(data,'text',12000),data.get('tables'))
    if path == '/api/preview-rubric':
        require(user['role'] == 'teacher', 'Teacher access required.',403)
        rubric = parse_rubric(rubric_input(data))
        require(not rubric['errors'], ' '.join(rubric['errors']))
        return {'criteria':rubric['criteria'], 'notes':rubric['notes'],
                'max_total':sum(c['max'] for c in rubric['criteria'])}
    if path == '/api/ai-draft':
        require(user['role'] == 'teacher', 'Teacher access required.',403)
        sid = data.get('id')
        with connect() as db:
            row = get_submission(db,sid)
            require(not row['published'], 'Published feedback cannot be replaced.',409)
            require(not row['review'], 'A teacher draft already exists. Continue reviewing it.',409)
        require(bool(os.environ.get('OPENAI_API_KEY')), 'No API key is configured. You can review this submission manually.',400)
        try:
            from openai import OpenAI
        except ImportError:
            raise Problem(400,'Install requirements.txt to enable AI feedback.')
        with AI_LOCK:
            today = now()[:10]
            if AI_USAGE['day'] != today:
                AI_USAGE.update(day=today,count=0)
            require(AI_USAGE['count'] < int(os.environ.get('DAILY_REQUEST_LIMIT','200')), 'Daily AI request limit reached.',429)
            AI_USAGE['count'] += 1
        rec = grade_answer(row['task'],row['rubric'],row['answer'],OpenAI(timeout=90,max_retries=0),sample_id=str(sid))
        # Store only the review data, not request payloads or API keys.
        draft = {k:rec.get(k) for k in ('parsed_result','status','issues','evidence_check')}
        run_records.clear()
        with connect() as db:
            result = db.execute('UPDATE submissions SET draft=? WHERE id=? AND published IS NULL AND review IS NULL',(json.dumps(draft),sid))
            require(result.rowcount == 1,'Feedback changed while AI was running. Refresh to see the latest version.',409)
        return {'message':'AI draft ready for teacher review.'}
    with connect() as db:
        db.execute('BEGIN IMMEDIATE')
        if path == '/api/assignments':
            require(user['role'] == 'teacher','Teacher access required.',403)
            title = text_field(data,'title',160)
            task = text_field(data,'task',6000)
            rubric = rubric_input(data)
            parsed = parse_rubric(rubric)
            require(not parsed['errors'], ' '.join(parsed['errors']))
            due = text_field(data,'due',10)
            try:
                datetime.strptime(due,'%Y-%m-%d')
            except ValueError:
                raise Problem(400,'Choose a valid due date.')
            aid = db.execute('INSERT INTO assignments(title,task,rubric,due,created,teacher_id) VALUES (?,?,?,?,?,?)',(title,task,rubric,due,now(),user['id'])).lastrowid
            kind = 'Assignment published'
        elif path == '/api/submit':
            require(user['role'] == 'student','Student access required.',403)
            aid = data.get('assignment_id')
            require(db.execute('SELECT id FROM assignments WHERE id=?',(aid,)).fetchone(),'Assignment not found.',404)
            answer = text_field(data,'answer',MAX_ANSWER_CHARS)
            reflection = text_field(data,'reflection',4000,False)
            previous = db.execute('SELECT * FROM submissions WHERE assignment_id=? AND student_id=? ORDER BY attempt DESC LIMIT 1',(aid,user['id'])).fetchone()
            attempt = 1
            if previous:
                require(previous['attempt'] < 2,'Two attempts have already been submitted.',409)
                require(previous['published'],'Wait for your teacher to publish feedback before submitting a revision.',409)
                require(bool(reflection),'Describe what you changed in your revision.')
                require(answer != previous['answer'], 'Your revision is unchanged. Make your changes before submitting.')
                attempt = 2
            db.execute('INSERT INTO submissions(assignment_id,student_id,attempt,answer,reflection,created) VALUES (?,?,?,?,?,?)',(aid,user['id'],attempt,answer,reflection,now()))
            kind = 'Revision submitted' if attempt == 2 else 'First draft submitted'
        elif path == '/api/correct-review':
            require(user['role'] == 'teacher','Teacher access required.',403)
            row=get_submission(db,data.get('id'))
            require(bool(row['published']), 'Publish the initial review before correcting it.',409)
            old=json.loads(row['review'])
            require(data.get('version') == old['updated'], 'This grade changed in another window. Refresh before correcting it.',409)
            reason=text_field(data,'reason',2000)
            later=db.execute('SELECT 1 FROM submissions WHERE assignment_id=? AND student_id=? AND attempt>?',
                             (row['assignment_id'],row['student_id'],row['attempt'])).fetchone()
            review=validate_review(data,row,db,True,enforce_tasks=not bool(later))
            if later:
                require([c['task'] for c in review['criteria']] == [c['task'] for c in old['criteria']],
                        'A later draft already exists. Keep its original revision tasks unchanged; you can correct scores and feedback.')
            before={k:v for k,v in old.items() if k not in ('updated','source')}
            after={k:v for k,v in review.items() if k not in ('updated','source')}
            require(before != after, 'Change a score or feedback before publishing a correction.')
            if not db.execute('SELECT 1 FROM review_history WHERE submission_id=?',(row['id'],)).fetchone():
                db.execute('INSERT INTO review_history(submission_id,version,review,reason,changed_by,changed_at) VALUES (?,1,?,?,?,?)',
                           (row['id'],row['review'],'Initial publication',user['id'],row['published']))
            version=db.execute('SELECT max(version) FROM review_history WHERE submission_id=?',(row['id'],)).fetchone()[0]+1
            db.execute('INSERT INTO review_history(submission_id,version,review,reason,changed_by,changed_at) VALUES (?,?,?,?,?,?)',
                       (row['id'],version,json.dumps(review),reason,user['id'],review['updated']))
            db.execute('UPDATE submissions SET review=? WHERE id=?',(json.dumps(review),row['id']))
            aid=row['assignment_id']
            kind='Grade correction published'
        elif path == '/api/review':
            require(user['role'] == 'teacher','Teacher access required.',403)
            row = get_submission(db,data.get('id'))
            require(not row['published'],'This feedback has already been published.',409)
            current_version = json.loads(row['review'])['updated'] if row['review'] else None
            require(data.get('version') == current_version,'This review was changed in another window. Refresh before saving.',409)
            require(type(data.get('publish',False)) == bool,'Invalid publish setting.')
            review = validate_review(data,row,db,data.get('publish',False))
            published = now() if data.get('publish') else None
            db.execute('UPDATE submissions SET review=?,published=? WHERE id=?',(json.dumps(review),published,row['id']))
            aid = row['assignment_id']
            if published:
                db.execute('INSERT INTO review_history(submission_id,version,review,reason,changed_by,changed_at) VALUES (?,1,?,?,?,?)',
                           (row['id'],json.dumps(review),'Initial publication',user['id'],published))
            kind = 'Feedback published' if published else 'Review draft saved'
        else:
            raise Problem(404,'Unknown action.')
        db.execute('INSERT INTO activity(actor,kind,assignment_id,created) VALUES (?,?,?,?)',(user['id'],kind,aid,now()))
    return {'message':kind + '.'}


class Handler(BaseHTTPRequestHandler):
    server_version = 'RubricCoach/1.0'

    def log_message(self, format, *args):
        pass

    def send(self, status, body, content_type='application/json; charset=utf-8', cookie=None):
        if not isinstance(body, bytes):
            body = json.dumps(body,allow_nan=False).encode()
        self.send_response(status)
        self.send_header('Content-Type',content_type)
        self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','same-origin')
        self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        if cookie:
            self.send_header('Set-Cookie',cookie)
        self.end_headers()
        self.wfile.write(body)

    def user(self):
        cookies = {}
        for piece in self.headers.get('Cookie','').split(';'):
            if '=' in piece:
                k,v = piece.strip().split('=',1)
                cookies[k] = v
        token = cookies.get('rc_session','')
        with SESSION_LOCK:
            session = SESSIONS.get(token)
            require(session and session['expires'] > time.time(),'Please sign in to continue.',401)
            uid = session['id']
        with connect() as db:
            return dict(db.execute('SELECT id,name,email,role FROM users WHERE id=?',(uid,)).fetchone())

    def do_GET(self):
        try:
            path = urlparse(self.path).path
            if path == '/api/state':
                return self.send(200,state(self.user()))
            if path == '/api/export':
                user = self.user()
                require(user['role'] == 'teacher','Teacher access required.',403)
                data = state(user)
                out = io.StringIO()
                writer = csv.writer(out)
                writer.writerow(['Student','Assignment','Attempt','Total','Maximum','Published at'])
                lookup = {a['id']:a for a in data['assignments']}
                for s in data['submissions']:
                    if s['published']:
                        a = lookup[s['assignment_id']]
                        values = [s['student_name'],a['title'],s['attempt'],s['total'],a['max_total'],s['published']]
                        writer.writerow([("'" + str(v)) if str(v).lstrip().startswith(('=','+','-','@')) else v for v in values])
                return self.send(200,out.getvalue().encode('utf-8-sig'),'text/csv; charset=utf-8')
            assets = {'/':('index.html','text/html; charset=utf-8'), '/app.js':('app.js','text/javascript; charset=utf-8'), '/rubric-editor.js':('rubric-editor.js','text/javascript; charset=utf-8'), '/style.css':('style.css','text/css; charset=utf-8')}
            require(path in assets,'Not found.',404)
            name,mime = assets[path]
            self.send(200,(ROOT/'static'/name).read_bytes(),mime)
        except Problem as e:
            self.send(e.status,{'error':e.message})

    def do_POST(self):
        try:
            origin = self.headers.get('Origin')
            require(request_origin_allowed(origin, self.headers.get('Host','')),'This request came from another site.',403)
            require(self.headers.get('Content-Type','').split(';')[0] == 'application/json','Use JSON requests.',415)
            try:
                length = int(self.headers.get('Content-Length','0'))
            except ValueError:
                raise Problem(400,'Invalid request size.')
            require(0 < length <= 15*1024*1024,'Request is empty or too large.',413)
            try:
                data = json.loads(self.rfile.read(length))
            except (ValueError,UnicodeDecodeError):
                raise Problem(400,'Invalid JSON request.')
            require(isinstance(data,dict),'Invalid request.')
            path = urlparse(self.path).path
            if path == '/api/login':
                email = text_field(data,'email',200).lower()
                password = text_field(data,'password',300)
                address = self.client_address[0]
                with SESSION_LOCK:
                    cutoff = time.time()-300
                    tries = [t for t in LOGIN_ATTEMPTS.get(address,[]) if t > cutoff]
                    require(len(tries) < 25,'Too many attempts. Try again in five minutes.',429)
                    LOGIN_ATTEMPTS[address] = tries + [time.time()]
                with connect() as db:
                    row = db.execute('SELECT * FROM users WHERE email=?',(email,)).fetchone()
                require(row and hmac.compare_digest(password_hash(password,row['salt']),row['password']),'Email or password is incorrect.',401)
                token = secrets.token_urlsafe(32)
                with SESSION_LOCK:
                    for stale in [k for k,v in SESSIONS.items() if v['expires'] < time.time()]:
                        del SESSIONS[stale]
                    SESSIONS[token] = {'id':row['id'],'expires':time.time()+12*3600}
                return self.send(200,{'message':'Signed in.'},cookie=session_cookie(token,43200))
            user = self.user()
            if path == '/api/logout':
                with SESSION_LOCK:
                    for piece in self.headers.get('Cookie','').split(';'):
                        if piece.strip().startswith('rc_session='):
                            SESSIONS.pop(piece.strip().split('=',1)[1],None)
                return self.send(200,{'message':'Signed out.'},cookie=session_cookie('',0))
            if path == '/api/read-file':
                filename = text_field(data,'name',200)
                extension = Path(filename).suffix.lower()
                require(extension in ('.txt','.md','.docx','.pdf'),'Upload a TXT, MD, DOCX, or text-based PDF file.')
                try:
                    raw = base64.b64decode(data.get('content',''),validate=True)
                except (ValueError,TypeError):
                    raise Problem(400,'The uploaded file is invalid.')
                require(len(raw) <= 10*1024*1024,'File must be 10 MB or smaller.')
                if extension in ('.txt','.md'):
                    try:
                        value = raw.decode('utf-8-sig')
                    except UnicodeDecodeError:
                        raise Problem(400,'Save your text file as UTF-8 and try again.')
                else:
                    try:
                        from file_reader import read_document
                    except ImportError:
                        raise Problem(400,'Install requirements.txt for Word and PDF uploads. You can paste the text or upload TXT now.')
                    with tempfile.TemporaryDirectory() as directory:
                        file = Path(directory)/('upload'+extension)
                        file.write_bytes(raw)
                        result = read_document(file)
                    require(not result['error'],result['error'] or 'Unreadable document.')
                    value = result['text']
                value = value.replace('\x00','').strip()
                require(bool(value),'No text found. Paste the text if your document is scanned.')
                require(len(value) <= MAX_ANSWER_CHARS,'Document exceeds the 12,000-character limit.')
                payload={'text':value, 'warnings':[]}
                if extension in ('.pdf','.docx'):
                    payload['warnings'].append('Text only was imported. Pictures, charts, diagrams, and handwriting are not assessed. Check the extracted text; your teacher must review other materials separately.')
                if data.get('purpose')=='rubric':
                    require(user['role']=='teacher','Teacher access required.',403)
                    tables=[]
                    if extension=='.docx':
                        from docx import Document
                        document=Document(io.BytesIO(raw))
                        tables=[[[cell.text.strip() for cell in row.cells] for row in table.rows] for table in document.tables]
                    try:
                        payload.update(import_rubric(value,tables))
                    except RubricError as e:
                        payload['import_error']=str(e)
                return self.send(200,payload)
            self.send(200,mutate(path,data,user))
        except Problem as e:
            self.send(e.status,{'error':e.message})
        except RubricError as e:
            self.send(400,{'error':str(e)})
        except (sqlite3.Error,TypeError,KeyError,OverflowError,ValueError):
            self.send(400,{'error':'The request could not be saved. Refresh and check your inputs.'})
        except Exception:
            self.send(500,{'error':'The action could not be completed. Your published feedback has not been replaced.'})


if __name__ == '__main__':
    init_db()
    host = os.environ.get('HOST','127.0.0.1')
    port = int(os.environ.get('PORT','7862'))
    server = ThreadingHTTPServer((host,port),Handler)
    print(f'Rubric Coach is ready at http://{host}:{port}',flush=True)
    print('Local classroom prototype. Demo password: learn-together (unless DEMO_PASSWORD is set).',flush=True)
    if '--open-browser' in sys.argv:
        import webbrowser
        threading.Timer(0.5, lambda: webbrowser.open(f'http://127.0.0.1:{port}')).start()
    if '--dev-reload' in sys.argv:
        def watch_local_source():
            watched=[ROOT/'app.py',ROOT/'rubric_editor.py']
            baseline=[p.stat().st_mtime_ns for p in watched]
            while True:
                time.sleep(1)
                try:
                    changed=[p.stat().st_mtime_ns for p in watched] != baseline
                except OSError:
                    continue
                if changed:
                    # Local development only. Saved classroom records remain in SQLite.
                    os.execv(sys.executable,[sys.executable]+[arg for arg in sys.argv if arg!='--open-browser'])
        threading.Thread(target=watch_local_source,daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.server_close()
