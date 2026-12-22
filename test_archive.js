const test=require('node:test')
const assert=require('node:assert/strict')
const {describe,collections,folderDate}=require('./archive.js')
const file=(name,date=null,video=false)=>describe({name,date,video})
test('Dates keep their precision and validate ranges',()=>{
  assert.equal(folderDate('2021_Лето').start,'2021')
  assert.equal(folderDate('2021_07_Лето').start,'2021-07')
  assert.equal(folderDate('2024_02_29_Парк').start,'2024-02-29')
  assert.equal(folderDate('2023_02_29_Парк'),null)
  assert.equal(folderDate('2026_03_15-22_Море').end,'2026-03-22')
  assert.equal(folderDate('2026_03_28-04_05_Море').end,'2026-04-05')
  assert.equal(folderDate('2026_12_28-01_05_Море').end,'2027-01-05')
  assert.equal(folderDate('2026_03_22-15_Море'),null)
})
test('EXIF controls timeline while the folder defines the event',()=>{
  const rows=[file('2024/2024_05_Парк/1.mov',null,true),
              file('2024/2024_05_Парк/Камера/2.jpg','2024-04-30T12:00:00')]
  const events=collections(rows,true)
  assert.equal(events.length,1)
  assert.equal(events[0].title,'Парк')
  assert.equal(events[0].cover.file,'2.jpg')
  assert.deepEqual(collections(rows,false).map(g=>g.key),['2024-05','2024-04'])
})
test('Distinct paths, missing dates, year-only folders',()=>{
  const rows=[file('A/2021_Лето/1.jpg'),file('B/2021_Лето/1.jpg'),file('a.png')]
  assert.equal(collections(rows,true).length,3)
  assert.deepEqual(collections(rows,false).map(g=>g.key),['2021',''])
})

const {memoryGroups,project}=require('./memories.js')
test('Anniversaries use local calendar days and exclude uncertain dates and videos',()=>{
  const rows=[file('2020_02_29_Парк/1.jpg'),file('2024_02_29_Сегодня/a.jpg'),
    file('2020_02_29-03_02_Море/b.jpg'),file('2020_02_Парк/c.jpg'),file('d.jpg'),
    file('video.mov','2020-02-29T23:58:00',true),file('e.jpg','2016-02-29T00:01:00')]
  const groups=memoryGroups(rows,new Date(2024,1,29))
  assert.deepEqual(groups[0].files.map(x=>x.file),['1.jpg','e.jpg'])
  assert.deepEqual(groups.map(g=>g.key),['today','2024','2020','2016'])
  assert.equal(memoryGroups(rows,new Date(2025,1,28)).some(g=>g.key==='today'),false)
})
test('Year highlights prioritize favorites, distribute months and keep all photos available',()=>{
  const rows=Array.from({length:24},(_,i)=>({...file('photo'+i+'.jpg','2022-'+String(i%12+1).padStart(2,'0')+'-'+(i<12?'01':'02')),id:i,fav:i===12}))
  const g=memoryGroups(rows,new Date(2026,11,22))[0]
  assert.equal(g.files.length,12)
  assert.equal(g.all.length,24)
  assert.equal(g.cover.id,12)
  assert.equal(new Set(g.files.map(x=>x.stamp.slice(0,7))).size,12)
})
test('Map projection respects hemispheres',()=>{
  assert.deepEqual(project(0,0),[.5,.5])
  assert.deepEqual(project(90,-180),[0,0])
  assert.deepEqual(project(-90,180),[1,1])
})
