'use strict'
const atlas={zoom:1,x:.5,y:.5,groups:[],drag:null}
function paintMap(){
  const frame=$('#mapFrame'), pins=$('#pins')
  if(!frame.clientWidth)return
  const z=atlas.zoom, w=frame.clientWidth,h=frame.clientHeight
  const limit=n=>Math.min(1-.5/z,Math.max(.5/z,n))
  atlas.x=limit(atlas.x)
  atlas.y=limit(atlas.y)
  const left=.5-atlas.x*z, top=.5-atlas.y*z
  $('#earth').style.transform='translate('+left*w+'px,'+top*h+'px) scale('+z+')'
  $('#zoomOut').disabled=z===1
  $('#zoomIn').disabled=z===32
  const cells=new Map()
  for(const g of atlas.groups){
    const [a,b]=project(...g.center)
    const x=(left+a*z)*w,y=(top+b*z)*h
    if(x<0||y<0||x>w||y>h)continue
    const key=Math.floor(x/40)+','+Math.floor(y/40)
    if(!cells.has(key))cells.set(key,{x,y,a,b,groups:[],count:0})
    const c=cells.get(key)
    c.groups.push(g)
    c.count+=g.files.length
  }
  pins.replaceChildren()
  for(const c of cells.values()){
    const pin=document.createElement('button')
    pin.className='pin'
    pin.textContent=c.count
    pin.style.left=Math.max(21,Math.min(w-21,c.x))+'px'
    pin.style.top=Math.max(18,Math.min(h-18,c.y))+'px'
    pin.title=c.groups.map(g=>g.title).join(', ')+' · '+c.count+' фото'
    pin.setAttribute('aria-label',pin.title)
    pin.onclick=()=>{
      if(c.groups.length===1){
        previousPage=page;opened=c.groups[0];page=0;render();scrollTo(0,0)
      }else if(z<32){
        atlas.x=c.a;atlas.y=c.b;atlas.zoom*=2;paintMap()
      }else{
        $('#nearby').replaceChildren()
        for(const g of c.groups){
          const b=document.createElement('button')
          b.textContent=g.title+' · '+g.files.length
          b.onclick=()=>{previousPage=page;opened=g;page=0;render();scrollTo(0,0)}
          $('#nearby').append(b)
        }
      }
    }
    pins.append(pin)
  }
}
function resetMap(){
  Object.assign(atlas,{zoom:1,x:.5,y:.5,drag:null})
  $('#nearby').replaceChildren()
  paintMap()
}
function travelGroups(query){
  const rows=items.filter(x=>!x.video&&x.place?.center)
  const options=[...new Set(rows.map(x=>x.stamp.slice(0,4)||'?'))]
  for(const y of ['',...options]){
    const b=document.createElement('button')
    b.textContent=y==='?'?'Без даты':y||'Все годы'
    b.classList.toggle('active',year===y)
    b.onclick=()=>{year=y;page=0;resetMap();render()}
    $('#years').append(b)
  }
  atlas.groups=placeGroups(rows.filter(x=>!year||(x.stamp.slice(0,4)||'?')===year))
    .filter(g=>[g.title,g.subtitle,...g.aliases].join(' ').toLowerCase().includes(query))
  $('#nearby').replaceChildren()
  paintMap()
  return atlas.groups
}
function memoriesView(query){
  const groups=memoryGroups(items)
  $('#albumInfo').textContent=(groups[0]?.key==='today'?'':'На эту дату нет снимков прошлых лет. ')+
    'В каждом году до 12 кадров из разных месяцев с приоритетом избранного.'
  return groups.filter(g=>g.title.toLowerCase().includes(query)||g.subtitle.toLowerCase().includes(query))
}
function memoryToggle(){
  const b=document.createElement('button')
  b.textContent=opened.expanded?'К подборке':'Все фото года · '+opened.all.length
  b.onclick=()=>{
    opened.expanded=!opened.expanded
    opened.files=opened.expanded?opened.all:yearlyHighlights(opened.all)
    page=0;render()
  }
  $('#albumInfo').append(b)
}
{
  const frame=$('#mapFrame')
  $('#zoomIn').onclick=()=>{atlas.zoom=Math.min(32,atlas.zoom*2);paintMap()}
  $('#zoomOut').onclick=()=>{atlas.zoom=Math.max(1,atlas.zoom/2);paintMap()}
  $('#resetMap').onclick=resetMap
  frame.onpointerdown=e=>{
    if(e.target.closest('button')||e.button!==0)return
    frame.setPointerCapture(e.pointerId)
    atlas.drag=[e.clientX,e.clientY,atlas.x,atlas.y]
  }
  frame.onpointermove=e=>{
    if(!atlas.drag||!frame.hasPointerCapture(e.pointerId))return
    const [x,y,a,b]=atlas.drag
    atlas.x=a+(x-e.clientX)/frame.clientWidth/atlas.zoom
    atlas.y=b+(y-e.clientY)/frame.clientHeight/atlas.zoom
    paintMap()
  }
  frame.onlostpointercapture=()=>{atlas.drag=null}
  new ResizeObserver(paintMap).observe(frame)
}
