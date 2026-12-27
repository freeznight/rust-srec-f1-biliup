(() => {
 const desk=document.getElementById('desk');if(!desk)return;
 const cards=[...desk.querySelectorAll('article[data-id]')], batch=desk.dataset.batch, token=desk.dataset.token;
 const key='editorial-drafts-v2:'+batch, status=document.getElementById('save-status'), count=document.getElementById('counts'), result=document.getElementById('result'), submit=document.getElementById('submit');
 let timer, busy=false, storing=Promise.resolve(), changed=new Set(), conflicts=new Set(), local={};
 try{local=JSON.parse(localStorage.getItem(key)||'{}')}catch{}
 function read(c){const f=n=>c.querySelector('[data-field="'+n+'"]').value;return {id:c.dataset.id,revision:Number(c.dataset.revision),title:f('title'),description:f('description'),tags:f('tags').split(/[,，]/).map(x=>x.trim()).filter(Boolean),note:f('note'),state:c.querySelector('input[type=radio]:checked').value}}
 function apply(c,r){for(const n of ['title','description','note','tags'])c.querySelector('[data-field="'+n+'"]').value=n==='tags'?r[n].join(','):r[n];for(const el of c.querySelectorAll('input[type=radio]'))el.checked=el.value===r.state;c.dataset.revision=r.revision}
 function retain(){try{localStorage.setItem(key,JSON.stringify(local));return true}catch{status.textContent='浏览器无法保存，尝试同步服务器';return false}}
 function counts(){const s={approved:0,skip:0,revise:0,pending:0};cards.forEach(c=>s[read(c).state]++);count.textContent='通过 '+s.approved+' · 不上传 '+s.skip+' · 修改 '+s.revise+' · 待审 '+s.pending}
 for(const c of cards){
  const id=c.dataset.id;const r=local[id];const base=Number(c.dataset.baseRevision);
  if(r&&r.revision===Number(c.dataset.revision)){apply(c,r);changed.add(id);c.classList.add('dirty')}
  const stale=r&&r.revision!==base?r:(Number(c.dataset.revision)!==base?read(c):null);
  if(stale){
   conflicts.add(id);const el=c.querySelector('.card-status');el.textContent='Saved draft belongs to an older revision. ';
   const restore=document.createElement('button');restore.type='button';restore.textContent='Review and restore my draft';
   restore.addEventListener('click',()=>{apply(c,{...stale,revision:base});conflicts.delete(id);edit(c);restore.remove()});el.append(restore);
  }
  c.addEventListener('input',()=>{if(!conflicts.has(id))edit(c)});c.addEventListener('change',()=>{if(!conflicts.has(id))edit(c)})
 }
 counts();
 function edit(c){const r=read(c);local[r.id]=r;changed.add(r.id);retain();counts();c.classList.add('dirty');c.querySelector('.card-status').textContent='修改已保留';status.textContent='已在本机保留，正在同步…';clearTimeout(timer);timer=setTimeout(sync,700)}
 async function request(path,rows){const res=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({batch,token,rows})});const data=await res.json();if(!res.ok)throw Error(data.error||'请求失败');return data}
 function sync(){if(busy||!changed.size)return;const rows=cards.filter(c=>changed.has(c.dataset.id)&&!conflicts.has(c.dataset.id)).map(read);storing=storing.catch(()=>{}).then(async()=>{try{await request('/desk/draft',rows);status.textContent='草稿已同步，刷新不丢失';status.className='saved'}catch{status.textContent='同步暂未成功，修改仍保留在浏览器，请勿关闭或清理浏览器缓存';status.className='problem'}})}
 document.getElementById('all-approve').addEventListener('click',()=>{if(busy)return;cards.forEach(c=>{if(!conflicts.has(c.dataset.id)){c.querySelector('input[value=approved]').checked=true;edit(c)}});counts()});
 submit.addEventListener('click',async()=>{if(busy)return;if(conflicts.size){result.textContent='Review the older saved drafts before submitting.';result.className='problem';return}busy=true;clearTimeout(timer);submit.disabled=true;desk.classList.add('busy');result.textContent='正在保存所有审核结果。若标题改变，将同步更新封面…';const rows=cards.map(read);for(const r of rows)local[r.id]=r;retain();try{await storing.catch(()=>{});const x=await request('/desk/commit',rows);for(const [id,v] of Object.entries(x.saved)){const c=cards.find(z=>z.dataset.id===id);c.dataset.revision=v.revision;c.dataset.baseRevision=v.revision;c.querySelector('[data-field=title]').value=v.title;c.classList.remove('dirty');c.querySelector('.card-status').textContent='已保存';delete local[id];changed.delete(id)}retain();const errors=Object.entries(x.errors||{});if(errors.length){result.textContent='部分操作未完成，但所有未完成的编辑仍已保留。可直接重试：\n'+errors.map(([id,msg])=>id+'：'+msg).join('\n');result.className='problem'}else{result.textContent=x.submission?'已提交 '+x.submission.clips.length+' 条通过的切片，未公开投稿。所有意见都已保存。':'所有审核意见已保存；本次没有选择上传的切片。';result.className='saved';status.textContent='已提交，修改已保存；可刷新查看新封面'}counts()}catch(err){result.textContent='提交未完成：'+err.message+'。全部编辑仍保留在本机，原地重试即可。';result.className='problem'}finally{busy=false;submit.disabled=false;desk.classList.remove('busy')}});
 if(changed.size)timer=setTimeout(sync,700);
})();
