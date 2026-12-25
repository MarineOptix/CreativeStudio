const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const html = fs.readFileSync(__dirname + '/../studio/panel.html','utf8');
const code = html.slice(html.indexOf('const tts=id=>'), html.indexOf('const sections = {'));
class Element {
  constructor(text='',value=''){
    this.text=text; this.value=value; this.options=[]; this.parentElement={};
  }
  replaceChildren(...items){this.options=items;this.value=items[0]?.value || '';}
  add(o){this.options.push(o);}
  append(...items){this.options.push(...items);}
  checkValidity(){return true;}
}
const fields={};
function $(id){
  assert(html.includes('id="'+id.slice(1)+'"'),id);
  return fields[id] ||= new Element();
}
const context={$,document:{createElement:()=>new Element()},Option:Element,
  busy:false,setBusy:v=>context.busy=v,keyConfigured:true,confirm:()=>false,
  boardDirty:false,promptDirty:false,audioFiles:[],api:async()=>({models:[{
    id:'test',name:'Test',voices:['one','two'],languages:['ru'],limit:100,
    char:0.00008,second:0,speed:[0.7,1.2],instructions:false
  }]})};
vm.runInNewContext(code,context);
(async()=>{
  context.renderSpeech({job:{format:{duration:6}},voiceover:{text:'Hello'},
    storyboard:{scenes:[{id:'scene-1',duration:2}]},takes:[]});
  await $('#tts-load').onclick();
  assert.equal($('#tts-voice').options.length,2);
  assert.match($('#tts-price').textContent,/\$0\.0004\b/);
  assert.equal($('#tts-speed').max,1.2);
  let posts=0;
  context.api=async(path,options)=>{
    posts++;
    assert.equal(path,'/api/voice-take');
    assert.equal(JSON.parse(options.body).voice,'one');
    return {name:'new.wav',url:'test',seconds:3,speech:{model:'test',input:'Hello'}};
  };
  $('#tts-run').onclick();
  assert.equal(posts,0);
  context.confirm=()=>true;
  $('#tts-run').onclick();
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(posts,1);
  const use=()=>$('#tts-list').options[0].options.at(-1);
  assert.equal(use().disabled,false);
  $('#tts-target').value='scene-1';
  $('#tts-target').onchange();
  assert.equal(use().disabled,true);
  console.log('Voice panel checks passed');
})().catch(err=>{console.error(err);process.exitCode=1;});
