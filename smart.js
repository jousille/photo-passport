'use strict'
{
  const panel=$('#smart'), message=$('#aiMessage'), query=$('#smart form input')
  const gridAI=$('#smartGrid'), zoom=$('#aiZoom'), state=$('#aiState')
  let timer, catalog, peopleMode=false, offset=0, hits=[], request=0
  function add(parent,tag,text=''){
    const node=document.createElement(tag)
    node.textContent=text
    parent.append(node)
    return node
  }
  async function api(action='',data={}){
    const res=await fetch(action?'smart/'+action:'smart',action?
      {method:'POST',body:JSON.stringify(data)}:{})
    if(!res.ok)throw Error('Проверьте подключение к приложению')
    const value=await res.json()
    if(value.error)throw Error(value.error)
    return value
  }
  async function status(action=''){
    clearTimeout(timer)
    try{
      const s=await api(action)
      const busy=s.phase==='running', bar=$('#smart progress')
      bar.hidden=!busy
      bar.max=s.total||1
      bar.value=s.done
      $('#analyse').hidden=busy
      $('#pauseAI').hidden=!busy
      $('#analyse').textContent=s.ready?'Обновить анализ':'Анализировать фото'
      state.textContent='Готово '+s.ready+' из '+s.total+' · Пропущено '+s.skipped+(s.message?' · '+s.message:'')
      if(busy&&panel.open)timer=setTimeout(()=>status(),900)
    }catch(e){state.textContent=e.message}
  }
  function enlarge(photo){
    preview($('#aiZoom div'),photo,true)
    $('#aiZoom p').textContent=photo.name
    zoom.showModal()
  }
  function faceCard(face){
    const photo=catalog.get(face.photo)
    if(!photo)return
    const card=add(gridAI,'figure')
    const btn=add(card,'button')
    btn.className='tile'
    btn.onclick=()=>enlarge(photo)
    const img=new Image()
    img.onload=()=>{
      const [x,y,w,h]=face.box
      const canvas=add(btn,'canvas')
      canvas.width=canvas.height=180
      const side=Math.max(w*img.width,h*img.height)*1.4
      canvas.getContext('2d').drawImage(img,(x+w/2)*img.width-side/2,
        (y+h/2)*img.height-side/2,side,side,0,0,180,180)
    }
    img.onerror=()=>btn.textContent='Нет превью'
    img.src='thumb/'+photo.id
    const field=add(card,'input')
    field.value=face.name
    field.placeholder='Имя'
    field.maxLength=64
    const save=add(card,'button','Сохранить')
    save.onclick=async()=>{
      try{
        await api('name',{id:face.id,name:field.value})
        await showPeople()
      }catch(e){message.textContent=e.message}
    }
  }
  function prompts(names=[]){
    const bar=$('#prompts')
    bar.replaceChildren()
    for(const name of [...names,'Люди на пляже','Кошка','Кофе','Покерный стол']){
      const b=add(bar,'button',name)
      b.onclick=()=>{query.value=name;find()}
    }
  }
  function pages(total){
    $('#aiBack').hidden=!offset
    $('#aiNext').hidden=offset+24>=total
  }
  async function showPeople(){
    const current=++request
    peopleMode=true
    try{
      const result=await api('people',{offset})
      if(current!==request)return
      gridAI.replaceChildren()
      message.textContent='Лиц в каталоге · '+result.total+'. Подпишите один или несколько примеров и ищите по имени. Чтобы убрать имя, сохраните пустое поле.'
      result.faces.forEach(faceCard)
      prompts(result.names)
      pages(result.total)
    }catch(e){message.textContent=e.message}
  }
  function showHits(){
    gridAI.replaceChildren()
    for(const id of hits.slice(offset,offset+24)){
      const photo=catalog.get(id)
      if(!photo)continue
      const figure=add(gridAI,'figure')
      const btn=add(figure,'button')
      btn.className='tile'
      preview(btn,photo)
      btn.onclick=()=>enlarge(photo)
      const label=add(figure,'figcaption',photo.name)
      label.title=photo.name
    }
    pages(hits.length)
  }
  async function find(){
    const current=++request
    peopleMode=false
    offset=0
    gridAI.replaceChildren()
    pages(0)
    message.textContent='Ищем в каталоге…'
    try{
      const result=await api('search',{query:query.value})
      if(current!==request)return
      hits=result.ids
      message.textContent=hits.length?'По сходству · '+hits.length+'. Проверьте совпадения вручную.':'Совпадений нет'
      showHits()
    }catch(e){if(current===request)message.textContent=e.message}
  }
  $('#openSmart').onclick=()=>{
    catalog=new Map(items.map(x=>[x.id,x]))
    panel.showModal()
    status()
  }
  $('#smartClose').onclick=()=>panel.close()
  panel.onclose=()=>clearTimeout(timer)
  $('#aiZoom button').onclick=()=>zoom.close()
  $('#people').onclick=()=>{offset=0;showPeople()}
  $('#analyse').onclick=()=>status('start')
  $('#pauseAI').onclick=()=>status('stop')
  $('#smart form').onsubmit=e=>{e.preventDefault();find()}
  $('#aiNext').onclick=()=>{offset+=24;peopleMode?showPeople():showHits()}
  $('#aiBack').onclick=()=>{offset=Math.max(0,offset-24);peopleMode?showPeople():showHits()}
  prompts()
}
