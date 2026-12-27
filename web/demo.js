const rows = [
 ['Mira Kapoor','The river trail it is. See you at six!',0],
 ['Design Circle','Shared the first round of sketches.',3],
 ['Kabir Rao','Coffee after the meeting?',1],
 ['Studio North','The prints are ready for pickup.',0],
 ['Anya Shah','That sounds perfect. Thanks!',0],
 ['Vikram Roy','Can you check the route?',1],
 ['Library','Your book is ready to collect.',0]
];
const start = new Date().setHours(15,42,0,0);
const chat = [
 'Still up for a ride tomorrow morning?',
 'Absolutely. I’ve just finished tuning the bike.',
 'Nice! Sunrise is at 6:18. Want to meet by the bridge?',
 'Let’s do it. I’ll bring coffee ☕',
 'Should we take the river trail or the hill loop?',
 'River trail. The light is beautiful there this time of year.',
 rows[0][1]
];
export function sample(id,all){
 const threads=rows.map(([display,last_body,unread],i)=>({display,last_body,unread,thread_id:i+1,address:'+1 202 555 01'+(20+i),last_date:start-i*2820000}));
 if(!id)return {threads:threads.slice(0,all?undefined:5),total_threads:threads.length};
 const t=threads[id-1], lines=id===1?chat:[t.last_body];
 const messages=lines.map((body,i)=>({body,type:i%2?2:1,date:t.last_date-(lines.length-1-i)*180000}));
 return {messages:messages.slice(all?0:-5),total:messages.length,address:t.address};
}
