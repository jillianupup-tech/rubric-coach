"""End-to-end HTTP workflow tests. Uses an isolated temporary database, never classroom data."""
import base64
import copy
import http.cookiejar
import json
from pathlib import Path
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from unittest.mock import patch

import app


class WorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        app.DB_PATH = Path(cls.temp.name)/'test.sqlite3'
        app.init_db()
        cls.server = app.ThreadingHTTPServer(('127.0.0.1',0),app.Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever,daemon=True)
        cls.thread.start()
        cls.url = f'http://127.0.0.1:{cls.server.server_port}'

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.temp.cleanup()

    def setUp(self):
        with app.SESSION_LOCK:
            app.LOGIN_ATTEMPTS.clear()

    def client(self,email=None):
        client = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        if email:
            self.assertEqual(self.request(client,'/api/login',{'email':email,'password':app.PASSWORD})[0],200)
        return client

    def request(self,client,path,data=None,origin=None):
        headers = {'Content-Type':'application/json'}
        if origin:
            headers['Origin']=origin
        request=urllib.request.Request(self.url+path,data=None if data is None else json.dumps(data).encode(),headers=headers)
        try:
            response=client.open(request)
        except urllib.error.HTTPError as e:
            response=e
        try:
            body=response.read()
            return response.status,json.loads(body) if response.headers.get_content_type()=='application/json' else body
        finally:
            response.close()

    def test_01_role_and_visibility_boundaries(self):
        anon=self.client()
        self.assertEqual(self.request(anon,'/api/state')[0],401)
        maya=self.client('maya@rubric.local')
        status,state=self.request(maya,'/api/state')
        self.assertEqual(status,200)
        self.assertEqual({s['student_id'] for s in state['submissions']},{2})
        self.assertEqual(state['roster'],[])
        self.assertNotIn('draft',state['submissions'][0])
        self.assertEqual(self.request(maya,'/api/review',{'id':2})[0],403)
        self.assertEqual(self.request(maya,'/api/assignments',{})[0],403)
        self.assertEqual(self.request(maya,'/api/ai-draft',{'id':2})[0],403)
        self.assertEqual(self.request(maya,'/api/export')[0],403)
        teacher=self.client('teacher@rubric.local')
        self.assertEqual(self.request(teacher,'/api/submit',{})[0],403)
        self.assertEqual(self.request(teacher,'/api/logout',{},'https://other.example')[0],403)

    def test_02_seed_matches_the_real_rubric(self):
        state=self.request(self.client('teacher@rubric.local'),'/api/state')[1]
        a=state['assignments'][0]
        for s in state['submissions']:
            if s['review']:
                self.assertEqual([c['criterion'] for c in s['review']['criteria']],[c['id'] for c in a['criteria']])
                for r,c in zip(s['review']['criteria'],a['criteria']):
                    self.assertIn(r['score'],c['allowed'])
                    self.assertTrue(app.quote_found(r['evidence'],s['answer']))

    def test_03_full_feedback_revision_cycle(self):
        teacher=self.client('teacher@rubric.local')
        student=self.client('noah@rubric.local')
        data={'title':'Reasoning practice','due':'2026-12-10','task':'Explain a claim with evidence.', 'rubric':'## Reasoning | 0, 1, 2\n2: Clear explanation.\n1: Partial explanation.\n0: Missing.'}
        self.assertEqual(self.request(teacher,'/api/assignments',data)[0],200)
        aid=self.request(student,'/api/state')[1]['assignments'][0]['id']
        send={'assignment_id':aid,'answer':'I think this is true.','reflection':''}
        self.assertEqual(self.request(student,'/api/submit',send)[0],200)
        self.assertEqual(self.request(student,'/api/submit',send)[0],409)
        sid=self.request(student,'/api/state')[1]['submissions'][-1]['id']
        review={'id':sid,'version':None,'publish':False,'criteria':[{'criterion':'c1','score':1,'feedback':'Explain why this is true.','evidence':'I think this is true.','task':'Add evidence and connect it to your claim.'}], 'overall':'A useful start. Explain your reasoning.','resolutions':{}}
        bad=copy.deepcopy(review);bad['criteria'][0]['score']=1.2
        self.assertEqual(self.request(teacher,'/api/review',bad)[0],400)
        bad=copy.deepcopy(review);bad['criteria'][0]['evidence']='Invented student quote'
        self.assertEqual(self.request(teacher,'/api/review',bad)[0],400)
        bad=copy.deepcopy(review);bad['publish']=True;bad['criteria'][0]['evidence']=''
        self.assertEqual(self.request(teacher,'/api/review',bad)[0],400)
        bad=copy.deepcopy(review);bad['publish']=True;bad['criteria'][0]['task']=''
        self.assertEqual(self.request(teacher,'/api/review',bad)[0],400)
        self.assertEqual(self.request(teacher,'/api/review',review)[0],200)
        hidden=self.request(student,'/api/state')[1]['submissions'][-1]
        self.assertIsNone(hidden['review'])
        self.assertIsNone(hidden['total'])
        stale=copy.deepcopy(review);stale['publish']=True
        self.assertEqual(self.request(teacher,'/api/review',stale)[0],409)
        current=self.request(teacher,'/api/state')[1]['submissions'][-1]
        review['version']=current['review']['updated'];review['publish']=True
        self.assertEqual(self.request(teacher,'/api/review',review)[0],200)
        published=self.request(student,'/api/state')[1]['submissions'][-1]
        self.assertEqual(published['total'],1)
        self.assertEqual(self.request(teacher,'/api/review',review)[0],409)
        self.assertEqual(self.request(teacher,'/api/ai-draft',{'id':sid})[0],409)
        send['answer']='My evidence supports the claim because the observed result matches it.'
        self.assertEqual(self.request(student,'/api/submit',send)[0],400)
        send['reflection']='I added evidence and connected it to my claim.'
        self.assertEqual(self.request(student,'/api/submit',send)[0],200)
        self.assertEqual(self.request(student,'/api/submit',send)[0],409)
        revised=self.request(student,'/api/state')[1]['submissions'][-1]
        review2={'id':revised['id'],'version':None,'publish':True,'criteria':[{'criterion':'c1','score':2,'feedback':'You now connect evidence and claim.','evidence':'My evidence supports the claim','task':''}],'overall':'Your reasoning is clearer.','resolutions':{}}
        self.assertEqual(self.request(teacher,'/api/review',review2)[0],400)
        review2['resolutions']={'c1':'resolved'}
        self.assertEqual(self.request(teacher,'/api/review',review2)[0],200)
        final=self.request(student,'/api/state')[1]['submissions'][-1]
        self.assertEqual(final['total'],2)
        self.assertEqual(final['review']['resolutions'],{'c1':'resolved'})
        with app.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM submissions WHERE assignment_id=?',(aid,)).fetchone()[0],2)
            self.assertEqual(db.execute('SELECT answer FROM submissions WHERE id=?',(sid,)).fetchone()[0],'I think this is true.')
        export=self.request(teacher,'/api/export')
        self.assertEqual(export[0],200)
        self.assertIn(b'Reasoning practice',export[1])
        self.assertNotIn(b'OPENAI',export[1])

    def test_04_input_and_file_validation(self):
        client=self.client('maya@rubric.local')
        result=self.request(client,'/api/read-file',{'name':'answer.txt','content':base64.b64encode('A readable response.'.encode()).decode()})
        self.assertEqual(result[0],200)
        self.assertEqual(result[1]['text'],'A readable response.')
        self.assertEqual(self.request(client,'/api/read-file',{'name':'script.html','content':'abcd'})[0],400)
        self.assertEqual(self.request(client,'/api/read-file',{'name':'answer.txt','content':'not base64!'})[0],400)
        self.assertEqual(self.request(client,'/api/read-file',{'name':'answer.txt','content':base64.b64encode(b'').decode()})[0],400)
        teacher=self.client('teacher@rubric.local')
        self.assertEqual(self.request(teacher,'/api/assignments',{'title':'Blank rubric','task':'Task','due':'2026-12-02','rubric':'no criteria'})[0],400)
        self.assertEqual(self.request(teacher,'/api/login',{'email':'teacher@rubric.local','password':'incorrect'})[0],401)
        self.assertEqual(self.request(client,'/api/logout',{})[0],200)
        self.assertEqual(self.request(client,'/api/state')[0],401)

    def test_05_word_pdf_import(self):
        try:
            from docx import Document
            from pypdf import PdfWriter
            import io
        except ImportError:
            self.skipTest('Install optional document dependencies to test DOCX/PDF.')
        client=self.client('noah@rubric.local')
        doc=Document();doc.add_paragraph('My Word response.')
        stream=io.BytesIO();doc.save(stream)
        result=self.request(client,'/api/read-file',{'name':'answer.docx','content':base64.b64encode(stream.getvalue()).decode()})
        self.assertEqual(result[0],200)
        self.assertEqual(result[1]['text'],'My Word response.')
        self.assertTrue(result[1]['warnings'])
        pdf=PdfWriter();pdf.add_blank_page(width=200,height=200)
        stream=io.BytesIO();pdf.write(stream)
        result=self.request(client,'/api/read-file',{'name':'empty.pdf','content':base64.b64encode(stream.getvalue()).decode()})
        self.assertEqual(result[0],400)
        self.assertIn('No text',result[1]['error'])

    def test_06_html_and_asset_routes(self):
        c=self.client()
        for path in ('/','/app.js','/style.css'):
            self.assertEqual(self.request(c,path)[0],200)
        self.assertEqual(self.request(c,'/../app.py')[0],404)
        self.assertEqual(self.request(c,'/data/rubric-coach.sqlite3')[0],404)

    def test_07_partial_drafts_remain_private(self):
        teacher=self.client('teacher@rubric.local')
        student=self.client('leo@rubric.local')
        state=self.request(teacher,'/api/state')[1]
        a=next(a for a in state['assignments'] if a['id']==1)
        review={'id':2, 'version':None, 'publish':False, 'overall':'Work in progress.', 'resolutions':{},
                'criteria':[{'criterion':c['id'],'score':None,'feedback':'','evidence':'','task':''} for c in a['criteria']]}
        review['criteria'][0]['score']=4
        review['criteria'][0]['feedback']='I am checking the calculations.'
        self.assertEqual(self.request(teacher,'/api/review',review)[0],200)
        student_row=self.request(student,'/api/state')[1]['submissions'][0]
        self.assertIsNone(student_row['review'])
        saved=next(x for x in self.request(teacher,'/api/state')[1]['submissions'] if x['id']==2)
        self.assertIsNone(saved['review']['criteria'][1]['score'])
        review['version']=saved['review']['updated'];review['publish']=True
        self.assertEqual(self.request(teacher,'/api/review',review)[0],400)
        self.assertIsNone(self.request(student,'/api/state')[1]['submissions'][0]['published'])

    def test_08_subject_templates_and_rubric_preview(self):
        teacher=self.client('teacher@rubric.local')
        state=self.request(teacher,'/api/state')[1]
        self.assertEqual({t['subject'] for t in state['templates']},{'Business','Science'})
        for template in state['templates']:
            code,result=self.request(teacher,'/api/preview-rubric',{'rubric':template['rubric']})
            self.assertEqual(code,200)
            self.assertGreater(result['max_total'],0)
        self.assertEqual(self.request(teacher,'/api/preview-rubric',{'rubric':'invalid'})[0],400)
        student=self.client('maya@rubric.local')
        self.assertEqual(self.request(student,'/api/preview-rubric',{'rubric':state['templates'][0]['rubric']})[0],403)
        self.assertEqual(self.request(student,'/api/state')[1]['templates'],[])

    def test_09_public_https_origin(self):
        with patch.dict(app.os.environ,{'PUBLIC_ORIGIN':'https://rubric.example'}):
            self.assertTrue(app.request_origin_allowed('https://rubric.example','internal:10000'))
            self.assertFalse(app.request_origin_allowed('https://rubric.example.evil.test','internal:10000'))
            self.assertFalse(app.request_origin_allowed('http://rubric.example','internal:10000'))
            self.assertFalse(app.request_origin_allowed('https://other.example','internal:10000'))
            self.assertIn('; Secure',app.session_cookie('test',60))
        with patch.dict(app.os.environ,{'PUBLIC_ORIGIN':''}):
            self.assertTrue(app.request_origin_allowed('http://127.0.0.1:7860','127.0.0.1:7860'))
            self.assertFalse(app.request_origin_allowed('https://other.example','127.0.0.1:7860'))
            self.assertNotIn('; Secure',app.session_cookie('test',60))

    def test_10_create_assignment_with_table_editor(self):
        teacher=self.client('teacher@rubric.local')
        editor={'notes':'Accept equivalent wording.','criteria':[{'name':'Reasoning','guidance':'',
            'levels':[{'score':0,'description':'No explanation.'},{'score':1,'description':'Partial explanation.'},{'score':2,'description':'Clear explanation.'}]}]}
        code,preview=self.request(teacher,'/api/preview-rubric',{'editor':editor})
        self.assertEqual(code,200)
        self.assertEqual(preview['max_total'],2)
        self.assertEqual(preview['notes'],'Accept equivalent wording.')
        data={'title':'Editor-created task','due':'2026-12-12','task':'Explain your evidence.','editor':editor}
        self.assertEqual(self.request(teacher,'/api/assignments',data)[0],200)
        saved=self.request(teacher,'/api/state')[1]['assignments'][0]
        self.assertEqual(saved['criteria'][0]['allowed'],[0,1,2])
        self.assertIn('Clear explanation.',saved['rubric'])
        editor['criteria'][0]['levels'][1]['score']=0
        self.assertEqual(self.request(teacher,'/api/preview-rubric',{'editor':editor})[0],400)

    def test_11_word_rubric_table_and_ambiguous_text(self):
        try:
            from docx import Document
            import io
        except ImportError:
            self.skipTest('Optional Word dependency not installed.')
        teacher=self.client('teacher@rubric.local')
        doc=Document();doc.add_paragraph('Do not deduct points for grammar.')
        table=doc.add_table(rows=2,cols=4)
        for cell,value in zip(table.rows[0].cells,['Criterion','2','1','0']):cell.text=value
        for cell,value in zip(table.rows[1].cells,['Explanation','Clear explanation','Partial explanation','No explanation']):cell.text=value
        stream=io.BytesIO();doc.save(stream)
        code,result=self.request(teacher,'/api/read-file',{'name':'rubric.docx','purpose':'rubric','content':base64.b64encode(stream.getvalue()).decode()})
        self.assertEqual(code,200)
        self.assertEqual(result['editor']['criteria'][0]['name'],'Explanation')
        self.assertEqual(result['editor']['criteria'][0]['levels'][0]['score'],2)
        self.assertIn('Do not deduct points for grammar.',result['editor']['notes'])
        self.assertTrue(result['warnings'])
        raw='Reasoning should be good. Use a fair grade.'
        code,result=self.request(teacher,'/api/read-file',{'name':'rubric.txt','purpose':'rubric','content':base64.b64encode(raw.encode()).decode()})
        self.assertEqual(code,200)
        self.assertEqual(result['text'],raw)
        self.assertIn('import_error',result)
        self.assertNotIn('editor',result)

    def test_12_correction_preserves_student_visible_history(self):
        teacher=self.client('teacher@rubric.local')
        student=self.client('maya@rubric.local')
        original=next(s for s in self.request(teacher,'/api/state')[1]['submissions'] if s['id']==1)
        correction=copy.deepcopy(original['review'])
        correction.update(id=1,version=original['review']['updated'],reason='',publish=True)
        correction['criteria'][0]['score']=2
        correction['criteria'][0]['feedback']='Corrected after checking item-level credit.'
        self.assertEqual(self.request(student,'/api/correct-review',correction)[0],403)
        self.assertEqual(self.request(teacher,'/api/correct-review',correction)[0],400)
        correction['reason']='An item-level credit entry was incorrect.'
        self.assertEqual(self.request(teacher,'/api/correct-review',correction)[0],200)
        current=self.request(student,'/api/state')[1]['submissions'][0]
        self.assertEqual(current['total'],4)
        self.assertEqual(current['answer'],original['answer'])
        self.assertEqual(current['published'],original['published'])
        self.assertEqual([h['version'] for h in current['history']],[2,1])
        self.assertEqual([h['total'] for h in current['history']],[4,3.5])
        self.assertEqual(current['history'][0]['reason'],correction['reason'])
        self.assertTrue(current['history'][0]['changed_at'])
        self.assertEqual(current['history'][1]['review'],original['review'])
        self.assertEqual(self.request(teacher,'/api/correct-review',correction)[0],409)
        correction['version']=current['review']['updated']
        correction['criteria']=current['review']['criteria']
        correction['overall']=current['review']['overall']
        self.assertEqual(self.request(teacher,'/api/correct-review',correction)[0],400)
        other=self.client('leo@rubric.local')
        self.assertNotIn(1,[s['id'] for s in self.request(other,'/api/state')[1]['submissions']])

    def test_13_original_revision_tasks_stay_stable(self):
        teacher=self.client('teacher@rubric.local')
        original=next(s for s in self.request(teacher,'/api/state')[1]['submissions'] if s['id']==3)
        self.assertTrue(original['revision_tasks_locked'])
        correction=copy.deepcopy(original['review'])
        correction.update(id=3,version=original['review']['updated'],reason='Correcting a scoring entry.',publish=True)
        correction['criteria'][0]['score']=2
        correction['criteria'][0]['task']='A different task after the student already revised.'
        self.assertEqual(self.request(teacher,'/api/correct-review',correction)[0],400)
        correction['criteria'][0]['task']=original['review']['criteria'][0]['task']
        self.assertEqual(self.request(teacher,'/api/correct-review',correction)[0],200)
        row=next(s for s in self.request(teacher,'/api/state')[1]['submissions'] if s['id']==3)
        self.assertEqual(row['review']['criteria'][0]['task'],original['review']['criteria'][0]['task'])
        self.assertEqual(len(row['history']),2)

    def test_14_database_migration_is_non_destructive(self):
        with app.connect() as db:
            before={table:db.execute('SELECT count(*) FROM '+table).fetchone()[0] for table in ('users','assignments','submissions','review_history')}
            old=list(db.execute('SELECT submission_id,version,review,reason FROM review_history ORDER BY id'))
        app.init_db();app.init_db()
        with app.connect() as db:
            after={table:db.execute('SELECT count(*) FROM '+table).fetchone()[0] for table in before}
            new=list(db.execute('SELECT submission_id,version,review,reason FROM review_history ORDER BY id'))
        self.assertEqual(before,after)
        self.assertEqual([tuple(r) for r in old],[tuple(r) for r in new])


if __name__=='__main__':
    unittest.main(verbosity=2)
