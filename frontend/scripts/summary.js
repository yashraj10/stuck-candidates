
(function(){var D=document,$=function(s,r){return [].slice.call((r||D).querySelectorAll(s))},id=function(i){return D.getElementById(i)};
// The Gmail button: copy the email text at once, inside the click (a later copy could be refused), then show the
// box beside the button with how to paste it and the "Open Gmail" link. One box at a time; Escape or the close
// control shuts it and puts the focus back on the button.
var gmOpen=null;
function gmHide(b){b.box.hidden=true;b.btn.setAttribute('aria-expanded','false');if(gmOpen===b)gmOpen=null}
function gmClose(){var b=gmOpen;if(b){gmHide(b);b.btn.focus()}}
$('.gm').forEach(function(btn){btn.hidden=false;var box=id(btn.getAttribute('aria-controls')),me={btn:btn,box:box},
 t=box.querySelector('.gmtext'),ok=box.querySelector('.gmok'),bad=box.querySelector('.gmfail'),go=box.querySelector('.gmopen');
 function show(copied){ok.hidden=!copied;bad.hidden=copied;t.hidden=copied;box.setAttribute('aria-labelledby',(copied?ok:bad).id);
  box.hidden=false;btn.setAttribute('aria-expanded','true');if(copied)go.focus();else{t.focus();t.select()}}
 function plain(){var c=D.createElement('textarea'),done=false;
  c.value=t.value;c.setAttribute('readonly','');c.style.position='fixed';c.style.opacity='0';
  D.body.appendChild(c);c.select();try{done=D.execCommand('copy')}catch(e){}D.body.removeChild(c);
  if(done)show(true);else if(navigator.clipboard&&navigator.clipboard.writeText)navigator.clipboard.writeText(t.value).then(function(){show(true)},function(){show(false)});else show(false)}
 // the list as a table and as plain text in one go, so Gmail pastes the table; the text alone if that is refused
 btn.addEventListener('click',function(){if(gmOpen)gmHide(gmOpen);gmOpen=me;var h=box.querySelector('.gmhtml');
  if(h&&window.ClipboardItem&&navigator.clipboard&&navigator.clipboard.write){try{navigator.clipboard.write([new ClipboardItem({'text/html':new Blob([h.innerHTML],{type:'text/html'}),'text/plain':new Blob([t.value],{type:'text/plain'})})]).then(function(){show(true)},plain)}catch(e){plain()}}
  else plain()});
 box.querySelector('.gmx').addEventListener('click',gmClose)});
D.addEventListener('keydown',function(ev){if(ev.key==='Escape'&&gmOpen){ev.preventDefault();gmClose()}});
// Info icons: the text shows on hover, focus or tap, beside the icon; Escape, moving away or tapping elsewhere closes
// it, and only one is open at a time. A tap keeps it open until tapped again. Without the script the text shows inline.
var tipOpen=null,tipTimer;
function tipHide(){clearTimeout(tipTimer);if(tipOpen){tipOpen.t.classList.remove('open');tipOpen.b.setAttribute('aria-expanded','false');tipOpen=null}}
function tipShow(b,pin){var t=id(b.getAttribute('aria-describedby'));clearTimeout(tipTimer);
 if(tipOpen&&tipOpen.b===b){if(pin)tipOpen.pin=true;return}tipHide();tipOpen={b:b,t:t,pin:!!pin};
 t.classList.add('open');b.setAttribute('aria-expanded','true');
 var r=b.getBoundingClientRect(),W=D.documentElement.clientWidth,H=D.documentElement.clientHeight,w=Math.min(340,W-16);
 t.style.width=w+'px';t.style.left=Math.max(8,Math.min(r.left-12,W-w-8))+'px';t.style.top=(r.bottom+8)+'px';
 if(r.bottom+8+t.offsetHeight>H-8&&r.top-8-t.offsetHeight>8)t.style.top=(r.top-8-t.offsetHeight)+'px'}
function tipLater(){if(tipOpen&&!tipOpen.pin){clearTimeout(tipTimer);tipTimer=setTimeout(tipHide,250)}}
function tipOff(ev){if(tipOpen&&!tipOpen.b.contains(ev.relatedTarget)&&!tipOpen.t.contains(ev.relatedTarget))tipHide()}
$('.info').forEach(function(b){var t=id(b.getAttribute('aria-describedby'));b.hidden=false;
 b.addEventListener('click',function(){if(tipOpen&&tipOpen.b===b&&tipOpen.pin)tipHide();else tipShow(b,true)});
 b.addEventListener('mouseenter',function(){tipShow(b,false)});b.addEventListener('focus',function(){tipShow(b,false)});
 b.addEventListener('mouseleave',tipLater);b.addEventListener('focusout',tipOff);
 t.addEventListener('mouseenter',function(){clearTimeout(tipTimer)});t.addEventListener('mouseleave',tipLater);t.addEventListener('focusout',tipOff)});
D.addEventListener('click',function(ev){if(tipOpen&&!tipOpen.b.contains(ev.target)&&!tipOpen.t.contains(ev.target))tipHide();
 $('.more[open]').forEach(function(d){if(!d.contains(ev.target))d.open=false})});
window.addEventListener('scroll',tipHide,true);window.addEventListener('resize',tipHide);
D.addEventListener('keydown',function(ev){if(ev.key!=='Escape')return;
 if(tipOpen){var b=tipOpen.b;tipHide();b.focus();ev.preventDefault();return}
 $('.more[open]').forEach(function(d){d.open=false;d.querySelector('summary').focus()})});
// Screens: one at a time, chosen by the address's # part, so the back button works. Without the script all show.
D.documentElement.classList.add('js');
var views=$('section.view'),links=$('.nav a.n');
var show=function(){var v=location.hash.slice(1);if(!views.some(function(s){return s.id===v}))v='stuck';
 views.forEach(function(s){s.classList.toggle('on',s.id===v)});
 links.forEach(function(a){if(a.getAttribute('href')==='#'+v)a.setAttribute('aria-current','page');else a.removeAttribute('aria-current')});window.scrollTo(0,0)};
window.addEventListener('hashchange',function(){tipHide();show()});show();
// Not stuck: one tab per group, one group shown at a time. Each group's info text moves beside its tab, out of the
// groups that are hidden.
var tabs=id('etabs');if(tabs){var groups=$('#else .grp[data-g]');tabs.hidden=false;
 groups.forEach(function(g){var t=g.querySelector('.tip');if(t)tabs.appendChild(t)});
 var tab=function(g){groups.forEach(function(x){x.hidden=x.dataset.g!==g});$('.tab',tabs).forEach(function(b){b.setAttribute('aria-pressed',b.dataset.g===g)})};
 tabs.addEventListener('click',function(ev){var b=ev.target.closest('.tab');if(b)tab(b.dataset.g)});tab(groups[0].dataset.g)}
// Rules: the page never works out who is stuck. It reads the rules she typed as she types, marks each changed row,
// and shows the bar only when something differs from the rules in use; the web version asks the server to count
// with them (while the file is kept in this tab), saves them in this browser, or applies them. Both offer the rules
// as a settings file.
var rf=id('rform');if(rf)rulesScreen(rf);
function rulesScreen(f){var web=f.dataset.web==='1',base=JSON.parse(f.dataset.settings),M=+f.dataset.stuck,
 rows=$('tr[data-status]',f),other=id('dother'),otherRow=other.closest('tr'),bar=id('rbar'),rn=id('rn'),cnt=id('rcount'),
 ap=id('rapply'),save=id('rsave'),dl=id('rdown'),menu=id('rmenu'),file=null,timer,seq=0;
 try{file=JSON.parse(sessionStorage.getItem('stuck-file')||'null')}catch(e){}
 menu.hidden=false;if(web&&!file)ap.hidden=true;
 function rule(st,d,c,nd,a){return c?{status:st,closed:true}:{status:st,min_days:d,closed:false,flag_without_date:nd,action:a}}
 function one(r){var g=function(s){return r.querySelector(s)};
  return r.hidden?null:rule(r.dataset.status,+g('.dy').value,g('.fn').checked,g('.nd').checked,g('.ac').value.trim())}
 function read(){return JSON.stringify({stages:rows.filter(function(r){return !r.hidden}).map(one),default_min_days:+other.value})}
 var original=JSON.stringify({stages:base.stages.map(function(s){return rule(s.status,s.min_days,!!s.closed,!!s.flag_without_date,s.action)}),
  default_min_days:base.default_min_days}),applied=read();
 rows.forEach(function(r){r.dataset.was=JSON.stringify(one(r))});
 function err(i,t){id(i.getAttribute('aria-describedby')).textContent=t;i.setAttribute('aria-invalid',t?'true':'false')}
 function valid(){var ok=true;$('.dy,.ac',f).forEach(function(i){var v=i.value.trim(),t='';if(!i.disabled&&!i.closest('tr').hidden){
  if(i.classList.contains('dy')){if(!/^\d+$/.test(v)||+v<1||+v>365)t='Enter whole days, 1 to 365'}else if(!v)t='Write the next step'}
  err(i,t);if(t)ok=false});return ok}
 function lock(r){var c=r.querySelector('.fn').checked;r.classList.toggle('fin',c);$('.dy,.nd,.ac',r).forEach(function(i){i.disabled=c})}
 function mark(r,c){r.classList.toggle('changed',c);r.querySelector('.chg').hidden=!c;return c?1:0}
 function keep(r){try{if(r===original)localStorage.removeItem('stuck-rules');else localStorage.setItem('stuck-rules',r)}catch(e){}}
 function bytes(s){var u=new Uint8Array(s.length);for(var i=0;i<s.length;i++)u[i]=s.charCodeAt(i);return u}
 function post(path,r){return fetch(path+'?as_of='+encodeURIComponent(file.day)+(path==='/check'?'&applied=1&before='+M:''),{method:'POST',body:bytes(file.data),
  headers:{'Content-Type':'text/csv','X-File-Name':encodeURIComponent(file.name),'X-Rules':encodeURIComponent(r)}})}
 function say(n){var d=n-M;return n+' would be stuck, '+(d?Math.abs(d)+(d>0?' more':' fewer')+' than now.':'the same as now.')}
 function changed(user){var ok=valid(),r=read(),dirty=r!==applied,n=++seq,k=0;clearTimeout(timer);
  rows.forEach(function(w){k+=mark(w,JSON.stringify(one(w))!==w.dataset.was)});k+=mark(otherRow,other.value.trim()!==other.defaultValue);
  bar.hidden=!dirty&&ok;rn.textContent=k===1?'1 rule changed.':k+' rules changed.';cnt.textContent='';
  dl.disabled=!ok;if(save)save.disabled=!ok;if(ap)ap.disabled=!ok||!dirty;
  if(!ok){cnt.textContent='Fix the entries marked in red first.';return}
  if(!web)return;
  if(!file){if(user)keep(r);if(dirty)cnt.textContent='Saved in this browser: they will be used the next time you upload a file.';return}
  if(!dirty)return;
  cnt.textContent='Checking…';
  timer=setTimeout(function(){post('/count',r).then(function(x){if(!x.ok)throw 0;return x.json()}).then(function(j){if(n===seq)cnt.textContent=say(j.stuck)},
   function(){if(n===seq)cnt.textContent=''})},300)}
 function edit(ev){if(ev.target.classList.contains('fn'))lock(ev.target.closest('tr'));changed(true)}
 f.addEventListener('input',edit);f.addEventListener('change',edit);
 id('rundo').onclick=function(){f.reset();rows.forEach(function(r){r.hidden=false;lock(r)});changed(true)};
 id('rorig').onclick=function(){menu.open=false;rows.forEach(function(r){var o=JSON.parse(r.dataset.o),g=function(s){return r.querySelector(s)};r.hidden=!o;
  if(o){g('.dy').value=o.d;g('.fn').checked=o.c;g('.nd').checked=o.f;g('.ac').value=o.a;lock(r)}});other.value=base.default_min_days;changed(true)};
 function download(){menu.open=false;var s=JSON.parse(f.dataset.settings),r=JSON.parse(read());s.default_min_days=r.default_min_days;
  s.stages=r.stages.map(function(x){if(x.closed)return x;var row=rows.filter(function(w){return w.dataset.status===x.status})[0],o={status:x.status,min_days:x.min_days,reason:row.dataset.reason,action:x.action};
   if(x.flag_without_date)o.flag_without_date=true;return o});
  var a=D.createElement('a');a.href=URL.createObjectURL(new Blob([JSON.stringify(s,null,2)+'\n'],{type:'application/json'}));a.download='stuck-settings.json';
  D.body.appendChild(a);a.click();D.body.removeChild(a)}
 dl.onclick=download;if(save)save.onclick=download;
 if(web)ap.onclick=function(){var r=read();keep(r);ap.disabled=true;cnt.textContent='Applying the rules…';
  post('/check',r).then(function(x){return x.text()}).then(function(page){history.replaceState(null,'','#stuck');D.open();D.write(page);D.close()},
   function(){ap.disabled=false;cnt.textContent='The rules could not be sent. Check your internet connection and try again.'})};
 changed(false)}
var list=id('list');if(!list)return;id('ctl').hidden=false;
var q=id('q'),fm=id('fm'),fs=id('fs'),fsc=id('fsc'),so=id('so'),hd=id('hd'),chips=id('chips'),count=id('count'),quick='all',limit=100,PAGE=100;
var all=$('tbody.c',list),KEY='stuck-done:'+D.title,done={};try{done=JSON.parse(localStorage.getItem(KEY)||'{}')}catch(e){}
function save(){try{localStorage.setItem(KEY,JSON.stringify(done))}catch(e){}}
var maxd=Math.max.apply(null,all.map(function(b){return +b.dataset.days}));
all.forEach(function(b){if(done[b.dataset.id])b.classList.add('done')});
function sorted(){var k=so.value,a=all.slice();a.sort(function(x,y){var dx=+x.dataset.days,dy=+y.dataset.days;
 if(k==='name')return x.dataset.name<y.dataset.name?-1:1;
 if(k==='mgr'){var mx=x.dataset.mgr||'￿',my=y.dataset.mgr||'￿';if(mx!==my)return mx<my?-1:1}
 if(k==='score'){var sx=x.dataset.score,sy=y.dataset.score;if(sx!==sy){if(sx==='')return 1;if(sy==='')return -1;return sy-sx}}
 if(k==='daysasc'){if((dx<0)!==(dy<0))return dx<0?1:-1;return dx-dy||(x.dataset.name<y.dataset.name?-1:1)}
 if((dx<0)!==(dy<0))return dx<0?1:-1;return dy-dx||(x.dataset.name<y.dataset.name?-1:1)});return a}
function scored(b){var t=b.dataset.score,n=+t,k=fsc.value;
 return k==='*'||(k==='none'?t==='':t!==''&&(k==='80'?n>=80:k==='60'?n>=60&&n<80:n<60))}
function match(b){var t=q.value.trim().toLowerCase();
 if(t&&b.querySelector('tr.m').textContent.toLowerCase().indexOf(t)<0)return false;
 if(fm.value!=='*'&&b.dataset.mgr!==fm.value)return false; if(fs.value!=='*'&&b.dataset.stage!==fs.value)return false;
 if(!scored(b))return false; if(hd.checked&&b.classList.contains('done'))return false;
 if(quick==='b3'&&b.dataset.band!=='b3')return false; if(quick==='longest'&&+b.dataset.days!==maxd)return false; return true}
function chip(label,fn){var c=D.createElement('button');c.type='button';c.className='chip';c.textContent=label;c.setAttribute('aria-label','Remove filter: '+label);c.onclick=function(){fn();render()};chips.appendChild(c)}
function render(){var a=sorted(),shown=0,total=0;
 a.forEach(function(b){list.appendChild(b);var ok=match(b);if(ok)total++;var vis=ok&&shown<limit;if(vis)shown++;b.classList.toggle('hide',!vis);if(!ok)b.querySelector('.sel').checked=false});
 chips.textContent='';var any=false;
 if(q.value.trim()){any=true;chip('"'+q.value.trim()+'"',function(){q.value=''})}
 if(fm.value!=='*'){any=true;chip(fm.value||'No hiring manager',function(){fm.value='*';if(quick==='nomgr')quick='all'})}
 if(fs.value!=='*'){any=true;chip(fs.value,function(){fs.value='*'})}
 if(fsc.value!=='*'){any=true;chip(fsc.options[fsc.selectedIndex].text,function(){fsc.value='*'})}
 if(quick==='b3'){any=true;chip(D.querySelector('.sum [data-q=b3]').dataset.label,function(){quick='all'})}
 if(quick==='longest'){any=true;chip('Longest wait',function(){quick='all'})}
 if(hd.checked){any=true;chip('Hiding done',function(){hd.checked=false})}
 if(any)chips.insertBefore(D.createTextNode('Filtered by: '),chips.firstChild);
 var nd=all.filter(function(b){return b.classList.contains('done')}).length;
 count.textContent=(any?'Showing '+total+' of '+all.length+'. ':'')+nd+' of '+all.length+' done';
 id('nores').classList.toggle('hide',total>0);list.classList.toggle('hide',total===0);
 id('morebox').classList.toggle('hide',total<=shown);
 var nl=id('nomgrlede');if(nl)nl.classList.toggle('hide',fm.value!=='');
 $('.sum button').forEach(function(b){var k=b.dataset.q,on=k==='nomgr'?fm.value==='':k===quick;b.setAttribute('aria-pressed',on)});
 bulk()}
function selected(){return all.filter(function(b){return !b.classList.contains('hide')&&b.querySelector('.sel').checked})}
function bulk(){var s=selected();id('bulk').classList.toggle('on',s.length>0);id('nsel').textContent=s.length+' selected';
 var vis=all.filter(function(b){return !b.classList.contains('hide')});id('all').checked=vis.length>0&&s.length===vis.length}
function text(b){var g=function(s){return b.querySelector(s).textContent};return '- '+g('.nm')+' ('+g('.sub')+', '+g('.st2')+'): '+g('.why')+'. '+(+b.dataset.days<0?'No status date':b.dataset.days+' days')+'. Next: '+g('.nx')+'.'}
function copy(lines,btn){var t=lines.join('\n');if(navigator.clipboard&&navigator.clipboard.writeText)navigator.clipboard.writeText(t).then(function(){var o=btn.textContent;btn.textContent='Copied';setTimeout(function(){btn.textContent=o},1400)},function(){})}
function reset(){q.value='';fm.value='*';fs.value='*';fsc.value='*';hd.checked=false;quick='all';limit=PAGE}
[q,fm,fs,fsc,so,hd].forEach(function(el){el.addEventListener(el===q?'input':'change',function(){limit=PAGE;if(el===fm&&quick==='nomgr')quick='all';render()})});
$('.sum button').forEach(function(b){b.addEventListener('click',function(){var k=b.dataset.q,on=b.getAttribute('aria-pressed')==='true';
 reset();if(!on){if(k==='nomgr')fm.value='';else quick=k}so.value='days';render()})});
id('clr').onclick=function(){reset();render()};id('morebtn').onclick=function(){limit+=PAGE;render()};
id('ftoggle').onclick=function(){var o=id('ctl').classList.toggle('openf');this.setAttribute('aria-expanded',o)};
list.addEventListener('click',function(ev){var x=ev.target.closest('.x');if(!x)return;var b=x.closest('tbody');var o=b.classList.toggle('open');x.setAttribute('aria-expanded',o)});
list.addEventListener('change',function(ev){if(ev.target.id==='all'){var on=ev.target.checked;all.forEach(function(b){if(!b.classList.contains('hide'))b.querySelector('.sel').checked=on})}bulk()});
function mark(v){selected().forEach(function(b){b.classList.toggle('done',v);if(v)done[b.dataset.id]=1;else delete done[b.dataset.id];b.querySelector('.sel').checked=false});save();render()}
id('bdone').onclick=function(){mark(true)};id('bundo').onclick=function(){mark(false)};
id('bclear').onclick=function(){all.forEach(function(b){b.querySelector('.sel').checked=false});bulk()};
id('bcopy').onclick=function(){copy(selected().map(text),this)};
$('.copym').forEach(function(b){b.onclick=function(){var m=b.dataset.m;copy([m].concat(sorted().filter(function(x){return x.dataset.mgr===m}).map(text)),b)}});
$('.showm').forEach(function(b){b.onclick=function(){reset();fm.value=b.dataset.m;render();b.closest('details').open=false;list.scrollIntoView()}});
var keep;window.addEventListener('beforeprint',function(){keep=so.value;so.value='mgr';var l=limit;limit=1e9;render();limit=l});
window.addEventListener('afterprint',function(){if(keep){so.value=keep;render()}});
render()})();
