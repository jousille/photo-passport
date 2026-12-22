'use strict'
let portraits=[],albumRequest=0,albumStatus=''
const countries=new Intl.DisplayNames(['ru'],{type:'region'})
function country(code){
  return code?countries.of(code):'Вне населённых пунктов'
}
function placeGroups(source=items){
  return groupBy(source.filter(x=>!x.video),x=>x.place?.key||'none').map(({key,files})=>{
    const p=files[0].place
    return {key,files,center:p?.center,cover:files[0],aliases:p?.aliases||[],title:p?.title||'Без геометки',
      subtitle:p?country(p.country):'Нет данных GPS'}
  }).sort((a,b)=>Number(a.key==='none')-Number(b.key==='none')||b.files.length-a.files.length)
}
async function albumsApi(action,data={}){
  const res=await fetch('smart/'+action,{method:'POST',body:JSON.stringify(data)})
  const result=await res.json()
  if(result.error)throw Error(result.error)
  return result
}
async function loadPortraits(focus){
  const request=++albumRequest
  portraits=[]
  albumStatus='Собираем альбомы…'
  opened=null
  render()
  try{
    const result=await albumsApi('albums')
    if(request!==albumRequest||view!=='portraits')return
    const refs=new Map(items.map((x,i)=>[x.id,{x,i}]))
    for(const group of result.groups){
      const faces=new Map()
      for(const face of group.members){
        if(refs.has(face.photo)&&!faces.has(face.photo))faces.set(face.photo,face)
      }
      const files=[...faces.keys()].sort((a,b)=>refs.get(a).i-refs.get(b).i).map(id=>refs.get(id).x)
      if(!files.length)continue
      const first=group.members[0]
      const g={key:String(group.anchor),title:group.name||'Лицо № '+group.anchor,
        subtitle:group.name?'По образцу':'Без имени',files,faces,first,cover:refs.get(first.photo)?.x||files[0]}
      portraits.push(g)
      if(focus&&group.members.some(f=>f.id===focus))opened=g
    }
    albumStatus=portraits.length?'':'В «Умном поиске» запустите анализ фото. Если лица не найдены, альбомы останутся пустыми.'
  }catch(e){albumStatus=e.message}
  if(view==='portraits'&&request===albumRequest)render()
}
function faceCover(node,g){
  const image=new Image()
  image.onload=()=>{
    const [x,y,w,h]=g.first.box
    const side=Math.max(w*image.width,h*image.height)*1.6
    const canvas=document.createElement('canvas')
    canvas.width=canvas.height=280
    canvas.getContext('2d').drawImage(image,(x+w/2)*image.width-side/2,(y+h/2)*image.height-side/2,side,side,0,0,280,280)
    node.replaceChildren(canvas)
  }
  image.onerror=()=>node.textContent='Нет превью'
  image.src='thumb/'+g.cover.id
}
function albumCards(query){
  const pool=view==='places'?placeGroups():portraits
  return pool.filter(g=>!query||[g.title,g.subtitle,...(g.aliases||[])].join(' ').toLowerCase().includes(query))
}
function albumHelp(){
  const panel=$('#albumInfo')
  panel.replaceChildren()
  if(view==='places'){
    panel.textContent='Примерно по GPS · ближайший населённый пункт в пределах 25 км. Источник данных – GeoNames.'
  }
  if(view!=='portraits')return
  panel.textContent='Совпадения предварительные. Укажите имя на одном кадре. Одинаковые имена объединяют примеры.'
  const refresh=document.createElement('button')
  refresh.textContent='Обновить альбомы'
  refresh.onclick=()=>loadPortraits()
  panel.append(refresh)
  if(!portraits.length){
    const analyse=document.createElement('button')
    analyse.textContent='Умный поиск'
    analyse.onclick=()=>$('#openSmart').click()
    panel.append(analyse)
  }
}
function faceActions(card,face){
  const button=document.createElement('button')
  button.textContent=face.name?'Изменить имя':face.separate?'Отдельно · изменить':'Уточнить лицо'
  button.className='editFace'
  button.onclick=()=>{
    const editor=$('#editPerson'),input=$('#faceName')
    input.value=face.name
    $('#faceNote').textContent='Пустое имя возвращает лицо к автоматической группировке.'
    faceCover($('#faceSample'),{first:face,cover:opened.files.find(x=>x.id===face.photo)})
    $('#faceSample').replaceChildren()
    async function change(action){
      try{
        await albumsApi(action,{id:face.id,name:input.value})
        editor.close()
        page=0
        $('input').value=''
        await loadPortraits(face.id)
      }catch(e){$('#faceNote').textContent=e.message}
    }
    $('#editPerson form').onsubmit=e=>{e.preventDefault();change('name')}
    $('#separateFace').onclick=()=>change('separate')
    editor.showModal()
  }
  card.append(button)
}
