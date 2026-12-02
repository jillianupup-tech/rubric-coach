// Frontend regression: one student must keep a separate latest draft for each assignment.
// Run with `node test_dashboard.cjs` when Node.js is installed.
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const source = fs.readFileSync(path.join(__dirname,'static/app.js'),'utf8');
new vm.Script(source);
const editorSource=fs.readFileSync(path.join(__dirname,'static/rubric-editor.js'),'utf8');
new vm.Script(editorSource);
const context = vm.createContext({document:{querySelector:()=>({})},structuredClone});
vm.runInContext(editorSource,context);
vm.runInContext(source.split("app.addEventListener('click'")[0],context);
const attempts = [
 {id:1,assignment_id:1,student_id:2,attempt:1,published:'yes'},
 {id:2,assignment_id:2,student_id:2,attempt:1,published:null},
 {id:3,assignment_id:1,student_id:2,attempt:2,published:null},
 {id:4,assignment_id:1,student_id:3,attempt:1,published:'yes'}
];
vm.runInContext('testAttempts='+JSON.stringify(attempts),context);
assert.equal(vm.runInContext('latest(testAttempts).length',context),3);
assert.equal(vm.runInContext('latest(testAttempts).find(s=>s.assignment_id===1&&s.student_id===2).id',context),3);
assert.equal(vm.runInContext('latestPublished(testAttempts).find(s=>s.student_id===2).id',context),1);
const fixture={
 user:{id:2,name:'Maya Chen',role:'student'},
 assignments:[1,2].map(id=>({id,title:'Assignment '+id,due:'2026-12-10',criteria:[{id:'c1',name:'Reasoning',allowed:[0,1,2],max:2,description:'Explain.'}],max_total:2})),
 submissions:[attempts[0],attempts[1]],templates:[]
};
vm.runInContext('S='+JSON.stringify(fixture),context);
const output=vm.runInContext('studentOverview()',context);
assert.match(output,/Feedback ready/);
assert.match(output,/Awaiting review/);
assert.doesNotMatch(output,/Not submitted/);
console.log('PASS: JavaScript syntax and six multiple-assignment regression assertions.');

const defaultEditor=vm.runInContext('RubricEditor.defaults()',context);
assert.equal(defaultEditor.criteria.length,3);
const imported=vm.runInContext('RubricEditor.fromText("## Calculation | 0-4 step 0.5\\nAward credit item by item.")',context);
assert.equal(imported.criteria[0].levels.length,9);
assert.equal(imported.criteria[0].guidance,'Award credit item by item.');
const publishedReview={criteria:[{criterion:'c1',score:1,feedback:'A published comment.',evidence:'A response.',task:'Explain your evidence.'}],overall:'Next step.',resolutions:{},updated:'2026-11-30T14:00:00+00:00'};
const version={version:1,total:1,teacher_name:'Teacher',reason:'Initial publication',changed_at:'2026-11-30T14:00:00+00:00',review:publishedReview};
const correctedFixture={user:{id:1,name:'Teacher',role:'teacher'},assignments:[fixture.assignments[0]],roster:[],templates:[],ai_available:false,submissions:[{id:1,assignment_id:1,student_id:2,student_name:'Maya Chen',attempt:1,published:'2026-11-30T14:00:00+00:00',created:'2026-11-30T13:00:00+00:00',answer:'A response.',review:publishedReview,total:1,history:[version],revision_tasks_locked:false}]};
vm.runInContext('S='+JSON.stringify(correctedFixture)+';sid=1;correcting=false;',context);
assert.match(vm.runInContext('reviewPage()',context),/Correct published feedback/);
vm.runInContext('correcting=true;',context);
const correctionHTML=vm.runInContext('reviewPage()',context);
assert.match(correctionHTML,/Reason for this correction/);
assert.match(correctionHTML,/Publish correction/);
assert.doesNotMatch(correctionHTML,/class="score-select"[^>]*disabled/);
const unsafe=structuredClone(correctedFixture.submissions[0]);unsafe.history[0].reason='<script>unsafe</script>';
vm.runInContext('unsafeSubmission='+JSON.stringify(unsafe),context);
assert.match(vm.runInContext('historyHTML(unsafeSubmission,S.assignments[0])',context),/&lt;script&gt;unsafe&lt;\/script&gt;/);
assert.match(vm.runInContext("scopeNotice('student')",context),/handwritten formulas/);
console.log('PASS: rubric conversion, editable corrections, escaped history, and assessment scope.');
