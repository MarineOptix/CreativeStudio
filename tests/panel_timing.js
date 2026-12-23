// Run with node tests/panel_timing.js from the repository root.
const assert = require('node:assert/strict');
const html = require('node:fs').readFileSync('studio/panel.html','utf8');
const section = (start,end) => html.slice(html.indexOf(start),html.indexOf(end,html.indexOf(start)));
class Field {
  constructor(tag) { this.tag=tag; this.children=[]; this.value=''; }
  append(...items) {this.children.push(...items);}
  replaceChildren(...items) {this.children=items;}
  addEventListener() {}
  querySelectorAll(tag) {return this.children.flatMap(n=>n.tag===tag?[n]:n.querySelectorAll(tag));}
}
const document={createElement:tag=>new Field(tag)};
const fields = {};
const $ = key => fields[key] ??= new Field('div');
const Option = Field;
let board = {};
$('#speech-rate').value='120';
const code = section('function price(n)','function chosenVideo') +
  section('let proposal = null;', 'const directorStatus =') +
  section('function displayProposal(p)', "$('#director-form').onsubmit") +
  section('function wavTiming(', 'function writeTiming(');
const {displayProposal, proposals, speechEstimate, wavTiming} = new Function('$','document','Option','board',
  code+';return {displayProposal, proposals, speechEstimate, wavTiming}')($,document,Option,board);
const sample = model => ({model, brief:'idea',script:'Test',narration:'hello world',source:'mock',
  cost:0.01,estimate:0.15,scenes:[{duration:5,prompt:'blue',estimate:0.15}]});
displayProposal(sample('A'));
$('#director-script').value='edited';
$('#director-scenes').querySelectorAll('textarea')[0].value='red';
displayProposal(sample('B'));
assert.equal($('#plan-history').children.length,2);
displayProposal(proposals[0]);
assert.equal($('#director-script').value,'edited');
assert.equal($('#director-scenes').querySelectorAll('textarea')[0].value,'red');
assert.equal(proposals.length,2);
assert.equal(speechEstimate({...sample('A'),narration:'word '.repeat(11)}).over,true);
assert.equal(speechEstimate({...sample('A'),narration:'word '.repeat(10)}).over,false);
assert.equal(wavTiming({seconds:10},[4,6]).warning,false);
assert.equal(wavTiming({seconds:12},[4,6]).warning,true);
assert.match(wavTiming({seconds:6.25},[4,6]).label,/сцене 2 на 2\.25/);
assert.match(wavTiming({seconds:4},[4,6]).label,/сцене 1/);
assert.equal(wavTiming({seconds:null},[4,6]).warning,true);
assert.equal(wavTiming(null,[4,6]),null);
console.log('Variant and timing tests passed');
