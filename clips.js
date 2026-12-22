'use strict'
const clipFields=['project','stage','kind','note']
function projectInfo(item){
  const c=item.content||{}
  return [item.search,c.project,c.stage,c.kind,c.note].join(' ').toLowerCase()
}
function projectMatch(item){
  const c=item.content||{}
  return (!$('#filterProject').value||c.project===$('#filterProject').value)&&
    (!$('#filterStage').value||c.stage===$('#filterStage').value)&&
    (!$('#filterKind').value||c.kind===$('#filterKind').value)&&
    (!$('#filterShape').value||item.shape===$('#filterShape').value)
}
function projectControls(){
  const visible=view==='content'
  $('#projectTools').hidden=!visible
  if(!visible)return
  const list=$('#filterProject'), old=list.value
  const names=[...new Set(items.map(i=>i.content?.project).filter(Boolean))].sort()
  list.replaceChildren(new Option('Все проекты',''),...names.map(n=>new Option(n,n)))
  if(names.includes(old))list.value=old
  $('#projects').replaceChildren(...[...new Set(['INAMORA','Alta Runa','INAMORA ART',...names])].map(n=>new Option(n,n)))
}
function getMeta(x,v){
  if(!v.videoWidth)return
  x.shape=v.videoWidth===v.videoHeight?'Квадрат':v.videoWidth>v.videoHeight?'Горизонтальное':'Вертикальное'
  x.details=x.shape+' · '+v.videoWidth+' × '+v.videoHeight+
    (Number.isFinite(v.duration)?' · '+v.duration.toFixed(1)+' с':'')
}
function clipPreview(node,x){
  const v=document.createElement('video')
  v.controls=true
  v.preload='metadata'
  v.playsInline=true
  const info=document.createElement('div')
  info.textContent=bytes(x.size)
  const grab=document.createElement('button')
  grab.textContent='Сохранить кадр JPEG'
  grab.disabled=true
  v.onloadedmetadata=()=>{
    getMeta(x,v)
    info.textContent=[x.details,bytes(x.size)].filter(Boolean).join(' · ')
  }
  v.onloadeddata=()=>{grab.disabled=!v.videoWidth}
  v.onerror=()=>{
    info.textContent='Браузер не смог воспроизвести этот формат. Откройте оригинал в системном плеере.'
    grab.disabled=true
  }
  grab.onclick=()=>{
    v.pause()
    const canvas=document.createElement('canvas')
    canvas.width=v.videoWidth;canvas.height=v.videoHeight
    canvas.getContext('2d').drawImage(v,0,0)
    canvas.toBlob(blob=>{
      if(!blob)return
      const link=document.createElement('a')
      link.href=URL.createObjectURL(blob)
      link.download=x.file.replace(/\.[^.]*$/,'')+'_'+v.currentTime.toFixed(2)+'.jpg'
      link.click()
      setTimeout(()=>URL.revokeObjectURL(link.href),30000)
    },'image/jpeg',.96)
  }
  node.replaceChildren(v,info,grab)
  v.src='clip/'+x.id
}
function showProject(item){
  $('#clipForm').hidden=view!=='content'
  if(view!=='content')return
  for(const field of clipFields)$('#clip-'+field).value=item.content?.[field]||''
  $('#savedClip').textContent=''
  $('#timeClip').hidden=!item.video
}
$('#timeClip').onclick=()=>{
  const video=$('#picture video')
  if(!video)return
  const t=Math.floor(video.currentTime),note=$('#clip-note')
  note.value=(note.value+' '+Math.floor(t/60)+':'+String(t%60).padStart(2,'0')+' ').trimStart()
  note.focus()
}
$('#clipForm').onsubmit=async e=>{
  e.preventDefault()
  const x=current[selected]
  const values=Object.fromEntries(clipFields.map(f=>[f,$('#clip-'+f).value]))
  try{
    const res=await fetch('content/'+x.id,{method:'POST',body:JSON.stringify(values)})
    if(!res.ok)throw Error()
    x.content=await res.json()
    if(current[selected]===x)$('#savedClip').textContent='Сохранено'
  }catch{$('#savedClip').textContent='Не удалось сохранить'}
}
for(const [filter,field] of [['#filterKind','#clip-kind'],['#filterStage','#clip-stage']]){
  for(const o of $(field).options)if(o.value)$(filter).add(o.cloneNode(true))
}
for(const el of document.querySelectorAll('#projectTools select'))el.onchange=()=>{page=0;render()}
let checking=false
$('#inspectClips').onclick=async()=>{
  if(checking){checking=false;return}
  checking=true
  const button=$('#inspectClips')
  const clips=items.filter(x=>x.video&&!x.shape)
  for(const [i,x] of clips.entries()){
    if(!checking||view!=='content')break
    button.textContent='Остановить · '+(i+1)+' / '+clips.length
    await new Promise(resolve=>{
      const v=document.createElement('video')
      const timer=setTimeout(end,8000)
      function end(){
        clearTimeout(timer);v.onerror=v.onloadedmetadata=null
        v.removeAttribute('src');v.load();resolve()
      }
      v.onloadedmetadata=()=>{getMeta(x,v);end()}
      v.onerror=end;v.preload='metadata';v.src='clip/'+x.id
    })
  }
  checking=false
  button.textContent='Определить формат видео'
  $('#shapeInfo').textContent='Определено · '+items.filter(x=>x.shape).length+' из '+items.filter(x=>x.video).length
  if(view==='content')render()
}
