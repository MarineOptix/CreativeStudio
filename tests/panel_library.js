const assert=require('node:assert/strict');
const html=require('node:fs').readFileSync(__dirname+'/../studio/panel.html','utf8');
const code=html.split('<script>')[1].split('</script>')[0];
new Function(code);
const filter=new Function(code.slice(code.indexOf('function vaultFilter'),code.indexOf('function vaultRender'))+'return vaultFilter;')();
const items=[{project:'A',kind:'video',prompt:'Blue ocean'},{project:'B',kind:'log',history:true},
             {project:'B',kind:'voice',model:'test',voice:'Emma',history:true}];
assert.equal(filter(items,'','','').length,2);
assert.equal(filter(items,'B','log','').length,2);
assert.equal(filter(items,'B','voice','EMMA test').length,1);
assert.equal(filter(items,'B','','ocean').length,0);
console.log('Library checks passed');
