
(function(){var D=document,id=function(i){return D.getElementById(i)},file=id('file'),drop=id('drop'),msg=id('msg'),
 chosen=null,saved=id('saved');
function say(t){msg.textContent=t}
function choose(f){chosen=f||null;if(chosen)say('')}
function rules(){try{return localStorage.getItem('stuck-rules')}catch(e){return null}}
// The file is kept in this tab (if small enough) so the Rules screen can count and apply changed rules with it.
// It is only ever sent back to this server, and the browser forgets it when the tab is closed.
function keep(u,name,day){try{sessionStorage.removeItem('stuck-file');if(u.length>$max_kept_bytes){return}
 var s='',i;for(i=0;i<u.length;i+=8192)s+=String.fromCharCode.apply(null,u.subarray(i,i+8192));
 sessionStorage.setItem('stuck-file',JSON.stringify({name:name,day:day,data:s}))}catch(e){try{sessionStorage.removeItem('stuck-file')}catch(f){}}}
function send(u,name,day){say('Checking '+name+'...');var h={'Content-Type':'text/csv','X-File-Name':encodeURIComponent(name)},
 r=rules();if(r)h['X-Rules']=encodeURIComponent(r);keep(u,name,day);
 fetch('/check?as_of='+encodeURIComponent(day),
  {method:'POST',body:u,headers:h})
 .then(function(r){return r.text()})
 .then(function(page){D.open();D.write(page);D.close();window.scrollTo(0,0)},
  function(){say('The file could not be sent. Check your internet connection and try again.')})}
function today(){var t=new Date(),two=function(n){return (n<10?'0':'')+n};  // the user's own clock, not the server's
 return t.getFullYear()+'-'+two(t.getMonth()+1)+'-'+two(t.getDate())}
id('asof').value=today();
if(saved){var r=rules(),same;try{same=!r||JSON.stringify(JSON.parse(r))===JSON.stringify(JSON.parse(saved.dataset.rules))}
 catch(e){same=false}saved.hidden=same;
 id('orig').onclick=function(ev){ev.preventDefault();try{localStorage.removeItem('stuck-rules')}catch(e){}saved.hidden=true}}
file.addEventListener('change',function(){choose(file.files[0])});
['dragenter','dragover'].forEach(function(e){drop.addEventListener(e,function(ev){ev.preventDefault();
 drop.classList.add('over')})});
['dragleave','drop'].forEach(function(e){drop.addEventListener(e,function(ev){ev.preventDefault();
 drop.classList.remove('over')})});
drop.addEventListener('drop',function(ev){var fs=ev.dataTransfer.files;if(fs.length){file.files=fs;choose(fs[0])}});
id('go').onclick=function(){if(!chosen){say('Choose a CSV file first, or try the sample file.');return}
 if(!id('asof').value){say('Choose the date to check as of.');return}
 var f=chosen;if(f.size>$max_upload_bytes){say(id('toobig').textContent);return}
 f.arrayBuffer().then(function(b){send(new Uint8Array(b),f.name,id('asof').value)},
  function(){say('That file could not be read. Try saving it again as CSV.')})};
id('try').onclick=function(){send(new TextEncoder().encode(id('sample').value),'sample_export.csv','$sample_as_of')};
})();
