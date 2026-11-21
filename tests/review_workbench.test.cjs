const {test} = require('node:test');
const assert = require('node:assert/strict');
const {visibleIndices, selectVisible, findingCopy, validateDraft, exportProblem} = require('../arena/review_eval/workbench.js');

const binding = 'a'.repeat(64);
const data = {
  contexts: [{id:'context', issues:[{id:'bug'}]}],
  items: [
    {id:'one', review_id:'first', context_id:'context'},
    {id:'two', review_id:'first', context_id:'context'},
    {id:'three', review_id:'other', context_id:'context'},
  ],
};
const decision = (id, verdict = 'novel_issue', extra = {}) => ({
  item_id:id, verdict, issue_id:null, duplicate_of:null,
  rationale:'Confirmed the cause.', evidence:'billing.py:12 and the regression.', ...extra,
});
const document = () => ({
  schema:'arena.review-workbench-judgments/1', workbench_sha256:binding,
  assessor:'calibration-assessor', method:'calibration', assessed_at:'2026-10-19',
  decisions:[decision('one')],
});
const form = () => ({verdict:'uncertain', issue_id:'', duplicate_of:'', rationale:'Work in progress', evidence:''});

test('an empty Reviewed filter selects no pending finding', () => {
  const indices = visibleIndices(data.items, new Map(), 'decided');
  assert.deepEqual(indices, []);
  assert.equal(selectVisible(indices, 0), -1);
});

test('next and previous traverse only matching findings', () => {
  const judgments = new Map([['one', decision('one')], ['three', decision('three')]]);
  assert.deepEqual(visibleIndices(data.items, judgments, 'decided'), [0, 2]);
  assert.deepEqual(visibleIndices(data.items, judgments, 'pending'), [1]);
  assert.equal(selectVisible([0, 2], 1), 2);
  assert.equal(selectVisible([0, 2], 4), 2);
});

test('uncertain decisions remain in To review and filtering preserves the population', () => {
  const judgments = new Map([['one', decision('one', 'uncertain')]]);
  assert.deepEqual(visibleIndices(data.items, judgments, 'pending'), [0, 1, 2]);
  assert.deepEqual(visibleIndices(data.items, judgments, 'all'), [0, 1, 2]);
  assert.equal(data.items.length, 3);
});

test('repeated title, summary and evidence are displayed once', () => {
  const copy = findingCopy({title:'The path is unsafe', summary:'The path is unsafe because it escapes the root.', evidence:'The path is unsafe because it escapes the root.'});
  assert.equal(copy.heading, 'The path is unsafe because it escapes the root.');
  assert.equal(copy.body, '');
  assert.equal(copy.notes, '');
});

test('distinct explanation and evidence stay available without invented filler', () => {
  const copy = findingCopy({title:'Unsafe path', summary:'The path can escape the root.', evidence:'resolvePath skips the containment check.', suggested_fix:'Check the resolved root.'});
  assert.equal(copy.body, 'The path can escape the root.');
  assert.match(copy.notes, /resolvePath skips the containment check/);
  assert.match(copy.notes, /Check the resolved root/);
  assert.doesNotMatch(findingCopy({title:'Issue',summary:'Issue'}).notes, /Not supplied|Pending/);
});

test('valid saved judgments and unfinished forms restore without mutation', () => {
  const value = document(); value.form_drafts = [['two', form()]];
  const before = JSON.stringify(value);
  const restored = validateDraft(value, data, binding);
  assert.equal(restored.decisions.size, 1);
  assert.equal(restored.forms.get('two').rationale, 'Work in progress');
  assert.equal(JSON.stringify(value), before);
});

test('a malformed form cannot overwrite a valid current draft', () => {
  const current = validateDraft(document(), data, binding);
  for (const change of [
    value => {value.form_drafts = [['two', {...form(),verdict:'invented'}]];},
    value => {value.form_drafts = [['two', {...form(),issue_id:'unknown'}]];},
    value => {value.form_drafts = [['two', {...form(),duplicate_of:'three'}]];},
    value => {value.form_drafts = [['two', form()],['two', form()]];},
    value => {value.form_drafts = [['two', {...form(),evidence:12}]];},
  ]) {
    const value = document(); change(value);
    assert.throws(() => validateDraft(value, data, binding));
    assert.equal(current.decisions.get('one').verdict, 'novel_issue');
  }
});

test('wrong bindings, repeated findings and unsupported fields are rejected', () => {
  for (const change of [
    value => {value.workbench_sha256 = 'b'.repeat(64);},
    value => {value.decisions.push(value.decisions[0]);},
    value => {value.decisions[0].item_id = 'unknown';},
    value => {value.decisions[0].extra = true;},
    value => {value.extra = true;},
    value => {value.decisions[0].rationale = ' ';},
  ]) {
    const value = document(); change(value);
    assert.throws(() => validateDraft(value, data, binding));
  }
});

test('issue and duplicate targets stay bound to their original review', () => {
  const value = document();
  value.decisions = [decision('one', 'known_issue', {issue_id:'bug'})];
  assert.equal(validateDraft(value, data, binding).decisions.size, 1);
  value.decisions.push(decision('two','duplicate',{duplicate_of:'one'}));
  assert.equal(exportProblem(value,data,binding,new Map()), null);
  value.decisions[1].duplicate_of = 'three';
  assert.throws(() => validateDraft(value,data,binding));
});

test('duplicate chains and unaccepted originals cannot export', () => {
  const value = document();
  value.decisions = [decision('one','false_positive'),decision('two','duplicate',{duplicate_of:'one'})];
  assert.match(exportProblem(value,data,binding,new Map()), /saved known or new issue/);
});

test('pending-only sessions cannot turn decisions into credit', () => {
  const value = document(); value.method = 'pending';
  assert.throws(() => validateDraft(value,data,binding), /Pending-only/);
  value.decisions[0].verdict = 'uncertain';
  assert.equal(exportProblem(value,data,binding,new Map()), null);
});

test('export requires saved forms and session metadata', () => {
  const value = document();
  assert.match(exportProblem(value,data,binding,new Map([['two',form()]])), /Save your edited/);
  value.assessor = '';
  assert.match(exportProblem(value,data,binding,new Map()), /Session/);
  value.assessor = 'calibration-assessor'; value.method = '';
  assert.match(exportProblem(value,data,binding,new Map()), /Session/);
});
