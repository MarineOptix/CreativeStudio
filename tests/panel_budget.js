const assert=require('node:assert/strict');
const html=require('node:fs').readFileSync(__dirname+'/../studio/panel.html','utf8');
const format=new Function(html.slice(html.indexOf('function budgetSummary'),html.indexOf('function budgetDraw'))+'return budgetSummary;')();
const summary=format({actual:0.1,held:0.2,limit:0.4,count:3,rows:[{actual:0.1},{actual:null}]});
assert(summary.includes('Остаток $0.1'));
assert(summary.includes('К сверке 1'));
assert(summary.includes('2 / 3'));
console.log('Budget panel checks passed');
