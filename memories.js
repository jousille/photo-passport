'use strict'
// Dates are civil dates, not UTC instants. A folder spanning several days
// identifies the year of a trip but cannot tell us the day of a single photo.
function anniversary(item){
  if(item.video)return ''
  if(item.date)return item.date.slice(0,10)
  const p=item.period
  return p&&p.start===p.end&&p.start.length===10?p.start:''
}
function yearlyHighlights(rows){
  const buckets=new Map()
  for(const x of rows){
    const key=x.stamp.slice(0,7)
    if(!buckets.has(key))buckets.set(key,[])
    buckets.get(key).push(x)
  }
  const picks=[], seen=new Set()
  const groups=[...buckets.values()]
  for(const group of groups)group.sort((a,b)=>Number(b.fav)-Number(a.fav)||a.stamp.localeCompare(b.stamp)||a.id-b.id)
  for(let i=0;i<12&&picks.length<12;i++){
    for(const group of groups){
      const x=group[i]
      if(!x)continue
      const moment=x.date||x.name
      if(seen.has(moment)&&!x.fav)continue
      picks.push(x)
      seen.add(moment)
      if(picks.length===12)break
    }
  }
  return picks.sort((a,b)=>a.stamp.localeCompare(b.stamp))
}
function memoryGroups(rows,today=new Date()){
  const md=[today.getMonth()+1,today.getDate()].map(x=>String(x).padStart(2,'0')).join('-')
  const years=new Map(), history=[]
  for(const x of rows){
    if(x.video||!x.stamp)continue
    const y=x.stamp.slice(0,4)
    if(!years.has(y))years.set(y,[])
    years.get(y).push(x)
    const date=anniversary(x)
    if(date&&Number(y)<today.getFullYear()&&date.slice(5)===md)history.push(x)
  }
  const groups=[]
  if(history.length){
    groups.push({key:'today',title:'В этот день',subtitle:today.toLocaleDateString('ru',{day:'numeric',month:'long'}),files:history})
  }
  for(const y of [...years.keys()].sort().reverse()){
    const all=years.get(y)
    groups.push({key:y,title:y+' · Кадры года',subtitle:'Из '+all.length+' фото',files:yearlyHighlights(all),all})
  }
  return groups.map(g=>({...g,cover:g.files.find(x=>x.fav)||g.files[0]}))
}
function project(lat,lon){
  return [(180+lon)/360,(90-lat)/180]
}
if(typeof module!=='undefined')module.exports={anniversary,yearlyHighlights,memoryGroups,project}
