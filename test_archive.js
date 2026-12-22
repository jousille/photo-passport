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
