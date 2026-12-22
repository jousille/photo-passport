'use strict'
// Chroma offsets indexed by input luminance. Keep texture instead of replacing
// pixels with palette swatches. The endpoints keep black and white neutral.
const rosePalette=[
  [0,0x000000],[29,0x211B1E],[80,0x88706B],[132,0xC29A99],
  [186,0xE2C0BD],[225,0xF4E6DD],[255,0xFFFFFF]
]
const roseCurve=Array.from({length:256},(_,i)=>{
  let n=1
  while(rosePalette[n][0]<i)n++
  const [a,left]=rosePalette[n-1], [b,right]=rosePalette[n]
  const [r,g,blue]=[16,8,0].map(shift=>{
    const lo=(left>>shift)&255,hi=(right>>shift)&255
    return lo+(hi-lo)*(i-a)/(b-a)
  })
  const y=.2126*r+.7152*g+.0722*blue
  return [r-y,g-y,blue-y]
})
const rosePresets=[
  {label:'Luxury Vintage 03 · Warm Rose',settings:{exposure:.2,contrast:12,temperature:9,rose:12,warmRose:55,saturation:-4,lights:-20,shadows:2,grain:12,soft:26}},
  {label:'Luxury Vintage 02 · Soft Rose',settings:{exposure:.2,contrast:12,temperature:4,rose:21,saturation:-6,lights:-14,shadows:-4,grain:14,soft:26}}
]
function gradePatch(p,s,seed){
  const gain=2**s.exposure,contrast=1+s.contrast/100,sat=1+s.saturation/100
  const strength=(s.warmRose||0)/100
  for(let i=0;i<p.length;i+=4){
    const r=p[i],g=p[i+1],b=p[i+2]
    const lum=.2126*r+.7152*g+.0722*b,t=lum/255,mid=4*t*(1-t)
    const lift=mid*(s.shadows*(1-t)+s.lights*t)
    seed=(Math.imul(seed,1664525)+1013904223)>>>0
    const noise=(seed/4294967296-.5)*s.grain*.55
    let base=(gain*lum-127.5)*contrast+127.5+lift+noise
    const k=sat*gain*contrast
    let red=mid*(s.temperature*.42+s.rose*.32)
    let green=-mid*s.rose*.26
    let blue=mid*(s.rose*.25-s.temperature*.42)
    if(strength){
      // Reduce tint on warm skin-like colours and vivid reds. This is a
      // continuous colour mask, not face detection or a geometric edit.
      const mask=Math.min(1,Math.max(0,(r-g)/28))*Math.min(1,Math.max(0,(g-b+16)/24))
      const vivid=Math.min(1,Math.max(0,(r-Math.max(g,b)-25)/60))
      const protect=Math.max(mask,vivid)
      const tint=strength*(1-.92*protect)*.72
      const curve=roseCurve[Math.round(lum)]
      const yellow=Math.min(1,Math.max(0,(Math.min(r,g)-b)/52))*(1-mask)
      const scale=1-strength*protect
      red=red*scale+curve[0]*tint
      green=green*scale+curve[1]*tint-6*yellow*strength
      blue=blue*scale+curve[2]*tint+34*yellow*strength
      // Compress hot highlights gently to preserve cream tones.
      if(base>205)base+=(205+50*(1-Math.exp(-(base-205)/50))-base)*Math.min(1,strength*1.75)
    }
    p[i]=base+(r-lum)*k+red
    p[i+1]=base+(g-lum)*k+green
    p[i+2]=base+(b-lum)*k+blue
  }
  return seed
}
if(typeof module!=='undefined')module.exports={rosePresets,gradePatch}
let batchMode=false
const picked=new Map()
function selectionState(){
  $('#selection').hidden=!batchMode
  $('#editSelection').textContent='Обработать · '+picked.size
  $('#editSelection').disabled=!picked.size
}
function attachPick(card,x){
  const b=document.createElement('button')
  b.className='batchPick'
  b.setAttribute('aria-label','Выбрать '+x.file)
  function sync(){
    b.setAttribute('aria-pressed',picked.has(x.id))
    b.textContent=picked.has(x.id)?'✓':'+'
    selectionState()
  }
  b.onclick=()=>{if(picked.has(x.id))picked.delete(x.id);else picked.set(x.id,x);sync()}
  card.append(b)
  sync()
}
if(typeof document!=='undefined'){
  const studio=$('#studio'), status=$('#studioStatus'), before=$('#original'), after=$('#adjusted')
  let photos=[],index=0,image=null,settings,history=[],revision=0,frame,stored=[],chosen=null
  let busy=false,stop=false
  const controls={
    exposure:['Экспозиция',-2,2,.05],contrast:['Контраст',-100,100],
    temperature:['Температура',-100,100],rose:['Оттенок',-100,100],
    warmRose:['Warm Rose',0,100],saturation:['Насыщенность',-100,100],lights:['Света',-100,100],
    shadows:['Тени',-100,100],grain:['Зерно',0,100],soft:['Мягкие края',0,100],
    zoom:['Масштаб',100,300],x:['По горизонтали',0,100],y:['По вертикали',0,100]
  }
  const start={ratio:'0',turn:0,zoom:100,x:50,y:50}
  for(const key in controls)start[key]??=0
  const colors=Object.keys(controls).filter(k=>!['zoom','x','y'].includes(k))
  const builtin=[
    ...rosePresets,
    {label:'Тёплая плёнка',settings:{temperature:24,contrast:8,lights:-18,shadows:14,grain:22}},
    {label:'Чёрно-белый',settings:{contrast:18,saturation:-100,shadows:6}}
  ]
  function paint(canvas,src,s,max,adjust){
    let w=src.naturalWidth,h=src.naturalHeight
    if(s.turn%2)[w,h]=[h,w]
    const [a,b]=s.ratio.split(':').map(Number)
    const r=b?a/b:w/h
    const cw=Math.min(w,h*r)*100/s.zoom,ch=cw/r
    const factor=max?Math.min(1,max/Math.max(cw,ch)):1
    canvas.width=Math.max(1,Math.round(cw*factor))
    canvas.height=Math.max(1,Math.round(ch*factor))
    const ctx=canvas.getContext('2d',{willReadFrequently:true})
    if(!ctx)throw Error('Кадр слишком большой. Уменьшите длинную сторону.')
    ctx.fillStyle='white'
    ctx.fillRect(0,0,canvas.width,canvas.height)
    ctx.save()
    ctx.scale(canvas.width/cw,canvas.height/ch)
    ctx.translate(w/2-(w-cw)*s.x/100,h/2-(h-ch)*s.y/100)
    ctx.rotate(s.turn*Math.PI/2)
    ctx.imageSmoothingQuality='high'
    ctx.drawImage(src,-src.naturalWidth/2,-src.naturalHeight/2)
    ctx.restore()
    if(!adjust)return
    const W=canvas.width,H=canvas.height
    if(s.soft&&'filter' in ctx){
      const copy=document.createElement('canvas')
      copy.width=W;copy.height=H
      const blur=copy.getContext('2d')
      blur.filter='blur('+Math.max(.8,Math.min(W,H)*.003)+'px)'
      blur.drawImage(canvas,0,0)
      blur.filter='none'
      const mask=blur.createRadialGradient(W/2,H/2,Math.min(W,H)*.22,W/2,H/2,Math.hypot(W,H)*.5)
      mask.addColorStop(0,'transparent');mask.addColorStop(1,'black')
      blur.globalCompositeOperation='destination-in'
      blur.fillStyle=mask;blur.fillRect(0,0,W,H)
      ctx.globalAlpha=s.soft/100
      ctx.drawImage(copy,0,0)
      ctx.globalAlpha=1;copy.width=1
    }
    let seed=123
    for(let y=0;y<H;y+=256){
      const patch=ctx.getImageData(0,y,W,Math.min(256,H-y)),p=patch.data
      seed=gradePatch(p,s,seed)
      ctx.putImageData(patch,0,y)
    }
  }
  function redraw(){
    cancelAnimationFrame(frame)
    frame=requestAnimationFrame(()=>{
      if(!image)return
      paint(before,image,settings,1152,false)
      paint(after,image,settings,1152,true)
    })
  }
  function refresh(){
    for(const key of Object.keys(controls)){
      $('#ed-'+key).value=settings[key]
      $('#ed-'+key).nextSibling.textContent=settings[key]
    }
    $('#ratio').value=settings.ratio
    $('#turn').value=settings.turn
    $('#undoEdit').disabled=!history.length
    $('#removeEdit').disabled=!chosen
    redraw()
  }
  function change(next){
    history.push({...settings})
    if(history.length>60)history.shift()
    settings={...settings,...next}
    refresh()
  }
  for(const [key,[name,min,max,step=1]] of Object.entries(controls)){
    const row=document.createElement('label')
    const b=document.createElement('input')
    b.type='range';b.min=min;b.max=max;b.step=step;b.id='ed-'+key
    row.append(name,b,document.createElement('output'))
    $(colors.includes(key)?'#sliders':'#framing').append(row)
    let previous
    b.oninput=()=>{
      previous??={...settings}
      settings[key]=Number(b.value)
      b.nextSibling.textContent=b.value
      redraw()
    }
    b.onchange=()=>{if(previous)history.push(previous);previous=null;refresh()}
  }
  $('#ratio').onchange=e=>change({ratio:e.target.value})
  $('#turn').onchange=e=>change({turn:Number(e.target.value)})
  $('#compare').oninput=e=>{after.style.clipPath='inset(0 0 0 '+(100-e.target.value)+'%)'}
  $('#undoEdit').onclick=()=>{if(history.length){settings=history.pop();refresh()}}
  $('#resetEdit').onclick=()=>{chosen=null;$('#versions').value='';$('#looks').value='';change(start)}
  async function api(action,data,headers={}){
    const res=await fetch('editor/'+action,{method:'POST',headers,body:data instanceof Blob?data:JSON.stringify(data)})
    if(!res.ok)throw Error('Проверьте подключение к программе')
    const result=await res.json()
    if(result.error)throw Error(result.error)
    return result
  }
  function menus(rows){
    stored=rows
    chosen=null
    for(const [selector,local] of [['#looks',false],['#versions',true]]){
      const el=$(selector)
      const options=rows.filter(x=>local?x.id!==-1:x.id===-1)
      if(!local)options.unshift(...builtin)
      el.replaceChildren(new Option(local?'Выберите версию':'Выберите пресет',''))
      options.forEach((v,i)=>el.add(new Option(v.label,String(i))))
      el.onchange=()=>{
        if(el.value==='')return
        const entry=options[Number(el.value)]
        chosen=entry.id===undefined?null:entry
        $('#lookName').value=chosen?.label||''
        $(local?'#looks':'#versions').value=''
        change(local?{...start,...entry.settings}:Object.fromEntries(colors.map(k=>[k,entry.settings[k]??0])))
      }
    }
    refresh()
  }
  async function save(local){
    const label=$('#lookName').value.trim(),id=local?photos[index].id:-1
    if(stored.some(s=>s.label===label&&s.id===id)&&!confirm('Обновить сохранённые настройки?'))return
    const rev=revision
    try{
      const rows=await api('save',{id,label,settings:local?settings:Object.fromEntries(colors.map(k=>[k,settings[k]]))})
      if(rev!==revision)return
      menus(rows)
      status.textContent='Сохранено · '+label
    }catch(e){status.textContent=e.message}
  }
  $('#newPreset').onclick=()=>save(false)
  $('#newVersion').onclick=()=>save(true)
  $('#removeEdit').onclick=async()=>{
    if(!chosen||!confirm('Удалить настройки «'+chosen.label+'»?'))return
    try{
      await api('remove',chosen)
      menus(await api('load',{id:photos[index].id}))
      status.textContent='Настройки удалены'
    }catch(e){status.textContent=e.message}
  }
  async function load(i){
    const rev=++revision
    index=i;image=null;before.width=after.width=1
    const photo=photos[i]
    $('#photoCounter').textContent=(i+1)+' / '+photos.length
    $('#photoName').textContent=photo.name
    $('#older').disabled=i===0
    $('#newer').disabled=i===photos.length-1
    $('#adjustments').disabled=$('#exportEdit').disabled=true
    status.textContent='Открываем снимок…'
    try{
      const src=new Image()
      src.src='large/'+photo.id
      const [rows]=await Promise.all([api('load',{id:photo.id}),src.decode()])
      if(revision!==rev)return
      image=src;menus(rows)
      status.textContent=''
      $('#adjustments').disabled=$('#exportEdit').disabled=false
    }catch{if(rev===revision)status.textContent='Не удалось открыть снимок'}
  }
  function open(list){
    if(!list.length)return
    photos=list;history=[];settings={...start}
    $('#lookName').value=''
    $('#compare').value=50
    $('#compare').oninput({target:$('#compare')})
    $('#exportEdit').textContent='Экспорт JPEG · '+list.length
    $('#editNote').textContent=list.length===1?'Оригинал останется без изменений':'Цвет и кадрирование применятся ко всем выбранным фото.'
    studio.showModal()
    load(0)
  }
  async function exportPhotos(){
    if(busy)return
    const recipe={...settings}, edge=Number($('#edge').value), quality=Number($('#quality').value)/100
    busy=true;stop=false
    $('#stopEdit').hidden=false
    $('#exportEdit').disabled=$('#exitStudio').disabled=$('#adjustments').disabled=true
    $('#older').disabled=$('#newer').disabled=true
    let session,done=0,last=''
    const errors=[]
    try{
      status.textContent='Выберите отдельную папку в системном окне'
      session=await api('begin',{ids:photos.map(x=>x.id)})
      if(session.cancelled){status.textContent='Экспорт отменён';return}
      for(const photo of photos){
        if(stop)break
        status.textContent='Обрабатываем '+(done+errors.length+1)+' из '+photos.length
        const src=new Image(),canvas=document.createElement('canvas')
        try{
          src.src='source/'+photo.id
          await src.decode()
          paint(canvas,src,recipe,edge,true)
          const blob=await new Promise(resolve=>canvas.toBlob(resolve,'image/jpeg',quality))
          if(!blob)throw Error('Не удалось создать JPEG')
          const result=await api('write',blob,{'X-Export':session.token,'X-Photo':String(photo.id)})
          last=result.name;done++
        }catch(e){errors.push(photo.name+' · '+e.message)}
        finally{canvas.width=1;src.removeAttribute('src')}
      }
      status.textContent=(stop?'Остановлено. ':'')+'Сохранено '+done+' из '+photos.length+' · '+session.folder+
        (done===1?' / '+last:'')+(errors.length?'\nОшибок · '+errors.length+'\n'+errors.slice(0,10).join('\n'):'')
    }catch(e){status.textContent=e.message}
    finally{
      if(session?.token)await api('finish',{token:session.token}).catch(()=>{})
      busy=false;$('#stopEdit').hidden=true
      $('#exportEdit').disabled=$('#exitStudio').disabled=$('#adjustments').disabled=false
      $('#older').disabled=index===0;$('#newer').disabled=index===photos.length-1
    }
  }
  $('#exportEdit').onclick=exportPhotos
  $('#stopEdit').onclick=()=>{stop=true}
  $('#older').onclick=()=>load(index-1)
  $('#newer').onclick=()=>load(index+1)
  $('#exitStudio').onclick=()=>studio.close()
  studio.oncancel=e=>{if(busy)e.preventDefault()}
  studio.onclose=()=>{revision++;image=null}
  $('#editOne').onclick=()=>open([current[selected]])
  $('#studioMode').onclick=()=>{
    batchMode=true
    if(!current.some(x=>!x.video))$('[data-view="photo"]').click()
    else render()
    selectionState()
    scrollTo(0,0)
  }
  $('#pickPage').onclick=()=>{
    for(const x of current.slice(page*size,(page+1)*size))if(!x.video)picked.set(x.id,x)
    render();selectionState()
  }
  $('#clearBatch').onclick=()=>{picked.clear();render();selectionState()}
  $('#endBatch').onclick=()=>{batchMode=false;$('#clearBatch').click()}
  $('#editSelection').onclick=()=>open([...picked.values()])
}
