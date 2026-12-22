'use strict'
{
  const panel=$('#clean'), zoom=$('#cleanZoom'), results=$('#cleanResults')
  const categories={
    exact:['Точные копии','Сравнение по SHA-256. В каждой группе оставляем минимум один экземпляр. Избранное, связанные файлы и жёсткие ссылки защищены в расчёте.'],
    similar:['Похожие','Сравниваем контуры и цвета. Первым показываем избранное или кадр, который стоит посмотреть в первую очередь по освещению, резкости и разрешению.'],
    quality:['Качество','Проверьте кадры вручную. Ночная съёмка, снег или мягкий фокус могут быть авторским выбором.'],
    errors:['Не прочитаны','Файл пуст, недоступен или его не удалось декодировать. Проверьте подключение диска и поддержку формата.']
  }
  let timer, reportData, catalog, tab='exact', offset=0, generation=0
  function node(tag,text,parent){
    const el=document.createElement(tag)
    el.textContent=text
    parent.append(el)
    return el
  }
  function card(parent,id,group,index){
    const x=catalog.get(id)
    if(!x)return
    const f=reportData.meta[id]
    const figure=node('figure','',parent)
    const button=node('button','',figure)
    button.className='tile'
    preview(button,x)
    button.title=x.name
    button.onclick=()=>{
      preview($('#cleanZoom div'),x,true)
      $('#cleanZoom p').textContent=x.name
      zoom.showModal()
    }
    const caption=node('figcaption','',figure)
    if(tab==='exact'){
      const status=group.eligible.includes(id)?'Лишняя копия':f.protected?'Защищено':index?'Проверить':'Оставить'
      node('strong',status+(x.fav?' · ♥':''),caption)
    }
    if(tab==='similar'&&index===0)node('strong','Первый выбор',caption)
    if(tab==='quality')node('strong',f.flags.join(' · '),caption)
    node('div',x.name,caption)
    if(f)node('div',bytes(f.size)+(f.pixels?' · '+(f.pixels/1e6).toFixed(1)+' Мп':''),caption)
  }
  function page(){
    const list=reportData[tab], container=$('#comparisons')
    for(const group of list.slice(offset,offset+10)){
      const ids=group.ids||group, article=node('article','',container)
      if(tab==='exact'||tab==='similar'){
        node('h3','Файлов в группе · '+ids.length+(tab==='exact'?'   /   Можно освободить до '+bytes(group.amount):''),article)
      }
      const row=node('div','',article)
      row.className='compare'
      let start=0
      const next=node('button','Ещё файлы',article)
      function showMore(){
        ids.slice(start,start+8).forEach((id,i)=>card(row,id,group,start+i))
        start+=8
        next.hidden=start>=ids.length
      }
      next.onclick=showMore
      showMore()
    }
    offset+=10
    $('#moreClean').hidden=offset>=list.length
    if(!list.length)node('p','Совпадений нет',container)
  }
  function select(name){
    tab=name
    offset=0
    const nav=$('#clean nav')
    nav.replaceChildren()
    for(const [key,[label]] of Object.entries(categories)){
      const b=node('button',label+' · '+reportData[key].length,nav)
      b.dataset.category=key
      b.classList.toggle('active',key===name)
      b.onclick=()=>select(key)
    }
    $('#cleanHelp').textContent=categories[tab][1]
    $('#comparisons').replaceChildren()
    $('#comparisons').classList.toggle('qualityList',tab==='quality'||tab==='errors')
    page()
  }
  async function sync(command=''){
    const request=++generation
    clearTimeout(timer)
    $('#runClean').disabled=true
    try{
      const response=await fetch('cleanup'+(command?'/'+command:''),{method:command?'POST':'GET'})
      if(!response.ok)throw Error()
      const s=await response.json()
      if(request!==generation)return
      const running=s.phase==='running'
      $('#runClean').hidden=running
      $('#runClean').textContent=s.phase==='done'?'Проверить заново':'Начать проверку'
      $('#cancelClean').hidden=!running
      const bar=$('#clean progress')
      bar.hidden=!running
      results.hidden=s.phase!=='done'
      $('#cleanStatus').textContent=s.step||''
      if(running){
        bar.max=s.total||1
        bar.value=s.done
        $('#cleanStatus').textContent+=' · '+s.done+' / '+s.total
        if(panel.open)timer=setTimeout(()=>sync(),700)
      }else if(s.phase==='done'){
        catalog=new Map(items.map(x=>[x.id,x]))
        reportData=s
        $('#cleanStatus').textContent='В каталоге · '+s.total+'   /   Не прочитано · '+s.errors.length
        $('#clean .metric').textContent='Можно освободить до '+bytes(s.possible)
        select(command?'exact':tab)
      }
    }catch{
      $('#cleanStatus').textContent='Не удалось получить результат. Проверьте, запущена ли программа.'
      $('#runClean').hidden=false
    }finally{
      if(request===generation)$('#runClean').disabled=false
    }
  }
  $('#openClean').onclick=()=>{panel.showModal();sync()}
  $('#closeClean').onclick=()=>panel.close()
  panel.onclose=()=>clearTimeout(timer)
  $('#runClean').onclick=()=>{tab='exact';sync('start')}
  $('#cancelClean').onclick=()=>sync('cancel')
  $('#moreClean').onclick=page
  $('#cleanZoom button').onclick=()=>zoom.close()
}
