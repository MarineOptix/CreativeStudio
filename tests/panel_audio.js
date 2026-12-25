const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const html=fs.readFileSync(__dirname+'/../studio/panel.html','utf8');
const code=html.slice(html.indexOf('const mx=id=>'),html.indexOf('const tts=id=>'));
class Element {
  constructor(text='',value=''){this.text=text;this.value=value;this.options=[];}
  replaceChildren(...rows){this.options=rows;this.value=rows[0]?.value || '';}
  append(...rows){this.options.push(...rows);}
  pause(){}
  removeAttribute(){}
}
const fields={};
function $(id){
  assert(html.includes('id="'+id.slice(1)+'"'),id);
  return fields[id] ||= new Element();
}
const requests=[];
const context={$,URL,Option:Element,document:{createElement:()=>new Element()},
  window:{addEventListener(){}},location:{href:'http://localhost:8765/',search:'?job=demo'},
  setBusy:x=>context.busy=x,busy:false,keyConfigured:true,confirm:()=>false,
  fetch:async(url,params)=>{
    assert.equal(url.search,'?job=demo');
    const req=JSON.parse(params.body);requests.push(req);
    return {ok:true,json:async()=>({mix:req.mix,files:[],revision:'updated'})};
  }};
vm.runInNewContext(code,context);
(async()=>{
  const mixer={mix:{voice:100,tracks:[]},files:[{id:'a',name:'Waves',seconds:3,url:'sample'}],revision:'original'};
  const data={job:{format:{duration:5}},mixer};
  context.renderMixer(data);
  $('#mix-bed').onclick();
  $('#mix-fx').onclick();
  assert.equal(mixer.mix.tracks[0].loop,true);
  assert.equal(mixer.mix.tracks[1].loop,false);
  $('#mix-rows').options[0].options.at(-1).onclick();
  assert.equal(mixer.mix.tracks.length,1);
  $('#mix-voice').oninput({target:{valueAsNumber:70}});
  context.renderMixer({...data,mixer:{...mixer,mix:{voice:100,tracks:[]}}});
  await $('#mix-save').onclick();
  assert.equal(requests[0].mix.voice,70);
  assert.equal(requests[0].mix.tracks.length,1);
  assert.equal(requests[0].revision,'original');
  context.api=async()=>({models:[{id:'bytedance-seed/seed-audio-1-5',limit:200,char:0,second:0.0025}]});
  context.speechUSD=n=>'$'+n;
  await $('#mix-rates').onclick();
  assert.match($('#mix-price').textContent,/0\.0025/);
  $('#mix-prompt').value='Wind';
  await $('#mix-generate').onclick();
  assert.equal(requests.length,1);
  console.log('Audio panel checks passed');
})().catch(err=>{console.error(err);process.exitCode=1;});
