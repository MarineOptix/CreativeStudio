// Run from the repository root with node tests/panel_visuals.js.
const assert = require('node:assert/strict');
const html = require('node:fs').readFileSync('studio/panel.html','utf8');
const code = html.slice(html.indexOf('let refFiles ='),html.indexOf('function updatePromptCost()'));
class Field {
  constructor(tag){ this.tag=tag;this.children=[]; }
  append(...items){ this.children.push(...items); }
  replaceChildren(...items){ this.children=items; }
}
const fields={};
const $=id=>fields[id]??=new Field(id);
const scene={id:'scene-02'}, board={revision:'0'};
const assets=[{id:'one',url:'/media/a',name:'A'}, {id:'two',url:'/media/b',name:'B'}];
let counter=0;
const deps={
  $, currentScene:()=>scene, currentPlan:{scenes:[{id:'scene-01'},scene]},board,boardDirty:false,
  busy:false, setBusy:()=>{},loadQuote:async()=>{}, videoRevision:'0',confirm:()=>true,
  document:{createElement:tag=>new Field(tag)},Option:Field,
  api:async(path,options)=>{
    assert.equal(path,'/api/visuals');
    const data=JSON.parse(options.body);
    assert.equal(data.revision,String(counter));
    if(data.action==='previous')return {id:'two',items:assets};
    assert.equal(data.action,'assign');
    return {revision:String(++counter),selection:data.selection};
  }
};
const ui = new Function(...Object.keys(deps),code+
  ';return {show:files=>{refFiles=files;showVisuals()},assignVisuals,visualSummary};')(...Object.values(deps));
(async()=>{
  $('#ref-scene').selectedIndex=1;
  ui.show(assets);
  assert.equal($('#ref-gallery').children.length,2);
  assert.equal($('#ref-previous').hidden,false);
  await ui.assignVisuals({first_frame:'one',last_frame:'two'});
  assert.equal($('#ref-selection').children.length,2);
  assert.match(ui.visualSummary(scene),/Первый кадр · A/);
  await ui.assignVisuals({references:['one']});
  assert.equal($('#ref-selection').children.length,1);
  await $('#ref-previous').onclick();
  assert.deepEqual(scene.visuals,{first_frame:'two'});
  await $('#ref-clear').onclick();
  assert.equal($('#ref-selection').children.length,0);
  assert.equal($('#ref-gallery').children.length,2);
  assert.equal(board.revision,'4');
  console.log('Reference gallery and assignment checks passed');
})().catch(err=>{console.error(err);process.exitCode=1;});
