import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createCalendarDataCache } from '../src/standard/notes/center/calendarDataCache.ts';
const fakeStorage = () => { const data = new Map<string,string>(); return {
 getItem:(k:string)=>data.get(k)??null, setItem:(k:string,v:string)=>{data.set(k,v)}, removeItem:(k:string)=>{data.delete(k)},data,
}; };

test('cache survives reload, stays account-scoped and expires', () => {
 const storage=fakeStorage();let time=1000;const options={storage,now:()=>time,maxAgeMs:100};
 const cache=createCalendarDataCache<{cachedAt:number;value:string}>('account:1',options);
 cache.set('2026',{cachedAt:time,value:'preview'});
 assert.equal(createCalendarDataCache<{cachedAt:number;value:string}>('account:1',options).get('2026')?.value,'preview');
 assert.equal(createCalendarDataCache('account:2',options).get('2026'),undefined);
 time=1101;assert.equal(cache.get('2026'),undefined);assert.equal(storage.getItem('account:1'),null);
});

test('LRU and size caps bound storage without an oversized result flushing useful entries', () => {
 const storage=fakeStorage();const cache=createCalendarDataCache<{cachedAt:number;value:string}>('bounded',{storage,now:()=>100,maxEntries:2,maxBytes:500});
 for(const key of ['a','b'])cache.set(key,{cachedAt:100,value:key});
 cache.get('a');cache.set('c',{cachedAt:100,value:'c'});
 assert.equal(cache.get('b'),undefined);assert.ok(cache.get('a'));assert.ok(cache.get('c'));
 cache.set('huge',{cachedAt:100,value:'x'.repeat(1000)});
 assert.ok(cache.get('a'));assert.equal(cache.get('huge'),undefined);
 assert.ok((storage.getItem('bounded')||'').length*2<=500);
 cache.clear();assert.equal(storage.getItem('bounded'),null);
});

test('invalid or blocked browser storage remains a usable memory cache', () => {
 const storage=fakeStorage();storage.setItem('broken','invalid json');
 assert.equal(createCalendarDataCache('broken',{storage}).get('x'),undefined);
 const blocked={getItem(){throw Error('blocked')},setItem(){throw Error('blocked')},removeItem(){throw Error('blocked')}};
 const cache=createCalendarDataCache<{cachedAt:number}>('blocked',{storage:blocked,now:()=>1});
 cache.set('x',{cachedAt:1});assert.ok(cache.get('x'));
});
