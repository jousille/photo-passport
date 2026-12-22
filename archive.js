// Calendar precision is kept as YYYY, YYYY-MM or YYYY-MM-DD.
function validDate(y,m,d){
  const date=new Date(Date.UTC(+y,+m-1,+d))
  return date.getUTCFullYear()===+y && date.getUTCMonth()===+m-1 && date.getUTCDate()===+d
}
function folderDate(label){
  const match=/^((?:19|20)\d{2})(?:_(\d{2})(?:_(\d{2})(?:-(?:(\d{2})_)?(\d{2}))?)?)?(?=_|$)/.exec(label)
  if(!match)return null
  const [prefix,y,m,d,endMonth,endDay]=match
  if(!validDate(y,m||1,d||1))return null
  const start=[y,m,d].filter(Boolean).join('-')
  let end=start
  if(endDay){
    const last=endMonth||m
    const year=+y+Number(!!endMonth && +last<+m)
    if(!validDate(year,last,endDay))return null
    end=[year,last,endDay].join('-')
    if(end<start)return null
  }
  return {start,end,prefix}
}
function describe(item){
  const path=item.name.split('/')
  const file=path.pop()
  const dates=path.map(folderDate)
  let i=path.length-1
  while(i>=0 && !(dates[i] && path[i].length>dates[i].prefix.length+1))i--
  if(i<0)i=path.length-1
  const folder=path.slice(0,i+1).join('/')
  const info=dates[i]
  const label=path[i]||''
  const title=(label.slice(info?.prefix.length||0).replaceAll('_',' ').trim()||label||'В корне архива')
  const period=dates.filter(Boolean).at(-1)
  const stamp=item.date?.slice(0,10)||period?.start||''
  return {...item,file,folder,title,stamp,period,search:item.name.replaceAll('_',' ').toLowerCase()}
}
function groupBy(rows,key){
  const map=new Map()
  for(const row of rows){
    const k=key(row)
    if(!map.has(k))map.set(k,[])
    map.get(k).push(row)
  }
  return [...map].map(([key,files])=>({key,files}))
}
function collections(rows,events){
  return groupBy(rows,x=>events?x.folder:x.stamp.slice(0,7)).map(({key,files})=>{
    const first=files[0]
    const cover=files.find(x=>!x.video)
    const period=events?folderDate(key.split('/').at(-1)):null
    const start=events?period?.start||files.at(-1).stamp||first.stamp:key
    const end=events?period?.end||first.stamp:key
    return {key,files,cover,start,end,title:first.title}
  }).sort((a,b)=>b.start.localeCompare(a.start)||a.key.localeCompare(b.key,'ru'))
}
if(typeof module!=='undefined')module.exports={describe,collections,folderDate}
