const $=id=>document.getElementById(id);
const demo=document.documentElement.dataset.mode==='demo';
const token=location.hash.slice(1)||sessionStorage.getItem('pairleaf-session');
if(location.hash){sessionStorage.setItem('pairleaf-session',token);history.replaceState(null,'',location.pathname)}
const sample=demo?(await import('./demo.js')).sample:null;
const key='pairleaf-stars-'+(demo?'demo':'live');
const stars=new Set(JSON.parse(localStorage.getItem(key)||'[]'));
let threads=[],active=null,tab='all',all=false,older=false,version=0,revision=0,signature='',lastHits=[],cursor=-1,timer,loading=false;
const colors=['#bde6d3','#f7d398','#d7cbfb','#ffa995','#b7d8f5','#f4bcd6'];
function node(tag,cls,text){const x=document.createElement(tag);x.className=cls;x.textContent=text??'';return x}
function face(t){
 const x=node('span','face',t.display.split(/\s+/).slice(0,2).map(w=>w[0]).join('').toUpperCase()||'#');
 x.style.background=colors[(t.thread_id-1)%colors.length];return x
}
const clock=ms=>new Date(ms).toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'});
function day(ms){const d=new Date(ms);return d.toDateString()===new Date().toDateString()?'Today':d.toLocaleDateString([],{month:'short',day:'numeric',year:'numeric'})}
function note(text){$('notice').hidden=!text;$('notice').textContent=text}
function toast(text){clearTimeout(timer);$('toast').textContent=text;$('toast').hidden=false;timer=setTimeout(()=>$('toast').hidden=true,1800)}
async function get(id,full){
 if(demo)return sample(id,full);
 const url=id?'/api/messages?thread_id='+id+'&':'/api/threads?';
 const res=await fetch(url+'limit='+(full?0:5),{headers:{'X-Pairleaf':token||''},cache:'no-store'});
 const data=await res.json();if(!res.ok)throw Error(data.error);return data
}
function list(){
 const q=$('search').value.toLowerCase().trim();
 const results=threads.filter(t=>(tab==='all'||(tab==='saved'?stars.has(t.thread_id):t.unread))&&[t.display,t.address,t.last_body].join(' ').toLowerCase().includes(q));
 $('count').textContent=results.length;
 const box=$('threads');box.replaceChildren();
 for(const t of results){
  const b=node('button','thread');b.setAttribute('aria-current',active?.thread_id===t.thread_id);
  const summary=node('div','summary'),title=node('div','line'),preview=node('div','line');
  title.append(node('b','',(stars.has(t.thread_id)?'★ ':'')+t.display),node('time','',day(t.last_date)==='Today'?clock(t.last_date):day(t.last_date)));
  preview.append(node('span','',t.last_body));
  if(t.unread)preview.append(node('strong','unread',t.unread));
  summary.append(title,preview);b.append(face(t),summary);
  b.onclick=()=>openThread(t);box.append(b)
 }
 if(!results.length)box.append(node('p','hint',threads.length?'No matches in loaded conversations.':'No conversations in the last 180 days.'))
}
function star(){const on=stars.has(active.thread_id);$('star').textContent=on?'★':'☆';$('star').setAttribute('aria-pressed',on)}
function openThread(t){
 active=t;older=false;signature='';$('query').value='';$('searchbar').hidden=true;
 $('welcome').hidden=true;$('chat').hidden=false;document.body.classList.add('reading');
 $('avatar').replaceChildren(face(t));$('name').textContent=t.display;$('number').textContent=t.address;
 $('stream').replaceChildren(node('p','hint','Loading messages…'));star();list();loadChat()
}
async function loadChat(){
 if(!active||$('cover').open)return;
 const current=++version;
 try{
  const data=await get(active.thread_id,older);
  if(current!==version)return;
  const sig=JSON.stringify(data);
  if(signature===sig)return;
  const box=$('stream'),before=box.scrollHeight,top=box.scrollTop;
  const bottom=!signature||before-top-box.clientHeight<60;
  const expanding=older&&!!$('older');
  signature=sig;box.replaceChildren();
  if(data.total>data.messages.length){
   const btn=node('button','','Show '+(data.total-data.messages.length)+' earlier');btn.id='older';
   btn.onclick=()=>{older=true;loadChat()};box.append(btn)
  }
  let label='';
  for(const m of data.messages){
   if(label!==day(m.date)){label=day(m.date);box.append(node('div','day',label))}
   const row=node('div','msg '+(m.type===2?'out':'in')), b=node('button','bubble',m.body);
   b.title='Copy message';b.onclick=async()=>{try{await navigator.clipboard.writeText(m.body);toast('Message copied')}catch{toast('Clipboard unavailable')}};
   row.append(b,node('time','',clock(m.date)+(m.type===3?' · Draft':m.type===5?' · Failed':'')));box.append(row)
  }
  if(!data.messages.length)box.append(node('p','hint','No messages'));
  box.scrollTop=expanding?top+box.scrollHeight-before:bottom?box.scrollHeight:top;
  find(0)
 }catch(e){if(current===version)note(e.message)}
}
async function sync(){
 if(loading||$('cover').open)return;
 const seq=revision;loading=true;
 try{
  const data=await get(null,all);
  if(seq!==revision)return;
  threads=data.threads;note('');list();
  $('more').hidden=threads.length>=data.total_threads;
  $('more').textContent='Show all '+data.total_threads+' conversations';
  $('stamp').textContent=demo?'Sample data':clock(data.fetched_at);
  if(active&&!threads.some(t=>t.thread_id===active.thread_id))closeThread();
  if(demo&&!active&&innerWidth>760&&threads.length)openThread(threads[0]);else await loadChat()
 }catch(e){if(seq===revision)note(e.message)}finally{loading=false}
}
function closeThread(){version++;active=null;signature='';$('stream').replaceChildren();$('chat').hidden=true;$('welcome').hidden=false;document.body.classList.remove('reading');list()}
function find(step){
 const q=$('query').value.toLowerCase().trim();
 document.querySelectorAll('.hit').forEach(x=>x.classList.remove('hit'));
 lastHits=q?[...document.querySelectorAll('.bubble')].filter(b=>b.textContent.toLowerCase().includes(q)):[];
 cursor=step&&lastHits.length?(cursor+step+lastHits.length)%lastHits.length:0;
 $('hits').textContent=q?(lastHits.length?cursor+1:0)+'/'+lastHits.length:'';
 const hit=lastHits[cursor];if(hit){hit.classList.add('hit');hit.scrollIntoView({block:'center'})}
}
function shade(){if($('cover').open)return;version++;revision++;$('cover').showModal();document.querySelector('main').style.visibility='hidden'}
$('resume').onclick=()=>{$('cover').close();document.querySelector('main').style.visibility='';sync()};
$('cover').oncancel=e=>e.preventDefault();
$('privacy').onclick=shade;
$('source').textContent=demo?'Demo':'Local SMS';
$('auto').checked=localStorage.getItem('pairleaf-auto')!=='off';
$('auto').onchange=()=>localStorage.setItem('pairleaf-auto',$('auto').checked?'on':'off');
$('more').onclick=()=>{all=true;sync()};
$('search').oninput=list;
$('refresh').onclick=()=>{if(!loading){sync();toast('Refreshing inbox…')}};
$('back').onclick=closeThread;
$('star').onclick=()=>{const id=active.thread_id;if(stars.has(id))stars.delete(id);else stars.add(id);localStorage.setItem(key,JSON.stringify([...stars]));star();list()};
$('find').onclick=()=>{$('searchbar').hidden=!$('searchbar').hidden;$('query').value='';find(0);if(!$('searchbar').hidden)$('query').focus()};
$('query').oninput=()=>find(0);
$('query').onkeydown=e=>{if(e.key==='Enter')find(e.shiftKey?-1:1)};
$('prev').onclick=()=>find(-1);$('next').onclick=()=>find(1);
document.querySelectorAll('nav button').forEach(b=>b.onclick=()=>{tab=b.dataset.tab;document.querySelectorAll('nav button').forEach(x=>x.setAttribute('aria-pressed',x===b));list()});
function theme(dark){document.documentElement.classList.toggle('dark',dark);$('theme').textContent=dark?'☀':'☾'}
theme(localStorage.getItem('pairleaf-theme')==='dark');
$('theme').onclick=()=>{theme(!document.documentElement.classList.contains('dark'));localStorage.setItem('pairleaf-theme',document.documentElement.className)};
document.onkeydown=e=>{if(e.key==='Escape')shade();if(e.key==='/'&&!$('cover').open&&e.target.tagName!=='INPUT'){e.preventDefault();$('search').focus()}};
setInterval(()=>{if(!document.hidden&&$('auto').checked&&!$('cover').open)sync()},8000);
sync()
