const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const ts = require('typescript');
const source = fs.readFileSync(path.join(__dirname,'../src/lib/reviewPilot.ts'),'utf8');
const compiled = ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
function library(fetch = () => {throw new Error('Unexpected network request');}, env = {}) {
  const exports = {};
  vm.runInNewContext(compiled,{exports,module:{exports},fetch,process:{env},AbortSignal,Set});
  return exports;
}
const side = (name,kind) => ({reviewer:{name,model:name,config:kind?{measurement_kind:kind}:{}}});
const report = (baseline,candidate) => ({comparisons:[{baseline,candidate}]});

test('two archived arms are identified as historical replay', () => {
  const {pilotSourceLabel,reviewSourceLabel} = library();
  assert.equal(pilotSourceLabel(report(side('first','replay'),side('second','replay'))),'Historical replay');
  assert.equal(reviewSourceLabel(side('first','replay')),'Archived replay');
});

test('a mixed comparison labels the pilot and each arm separately', () => {
  const {pilotSourceLabel,reviewSourceLabel} = library();
  assert.equal(pilotSourceLabel(report(side('first','replay'),side('second'))),'Mixed sources');
  assert.equal(reviewSourceLabel(side('first','replay')),'Archived replay');
  assert.equal(reviewSourceLabel(side('second')),'Captured review');
});

test('calibration is never labeled as fresh reviewer evidence', () => {
  const {pilotSourceLabel,reviewSourceLabel} = library();
  assert.equal(reviewSourceLabel(side('fixture')),'Calibration');
  assert.equal(pilotSourceLabel(report(side('control'),side('fixture'))),'Calibration');
});

test('read token remains in the server fetch header', async () => {
  let request;
  const {fetchReviewPilot} = library(async (url,options) => {request={url,options};return {status:200,ok:true,json:async()=>({schema:'arena.review-pilot/1'})};},{ARENA_API_URL:'http://local.test/',ARENA_API_READ_TOKEN:'test-token'});
  assert.equal((await fetchReviewPilot()).status,'ready');
  assert.equal(request.url,'http://local.test/review-pilot');
  assert.equal(request.options.headers['x-arena-read-token'],'test-token');
  assert.equal(request.options.cache,'no-store');
});

for (const [code,status] of [[404,'empty'],[409,'invalid'],[401,'unavailable'],[500,'unavailable']]) {
  test(`API status ${code} produces the ${status} state without scores`,async()=>{
    const {fetchReviewPilot} = library(async()=>({status:code,ok:false}));
    const result = await fetchReviewPilot();
    assert.equal(result.status,status);
    assert.equal(result.report,undefined);
  });
}

test('an unreachable API produces an unavailable state',async()=>{
  const {fetchReviewPilot} = library(async()=>{throw new Error('network unavailable');});
  assert.equal((await fetchReviewPilot()).status,'unavailable');
});
