import assert from 'node:assert/strict';
import test from 'node:test';
import {
  RESUME_NODE_MAX_HEIGHT,
  RESUME_NODE_MIN_HEIGHT,
  buildResumeTimeAxis,
  buildResumeTimeline,
  resumeDateCoordinate,
  type ResumeEntry,
  type ResumeLane,
} from '../src/standard/author-contact/resume.ts';

const entry = (id: string, startDate: string, endDate = startDate, paragraphs = ['正文']): ResumeEntry => ({
  id, startDate, endDate, title: id, paragraphs,
});

test('resume time axis is one shared piecewise logarithmic calendar across lanes', () => {
  const dates = ['2011/9/1', '2011/9/10', '2011/9/1', '2012/9/10', '2013/9/12'].map(resumeDateCoordinate);
  const axis = buildResumeTimeAxis(dates);
  assert.deepEqual(axis.dates, [...new Set(dates)].sort((left, right) => left - right));
  assert.equal(axis.gaps.length, axis.dates.length);
  assert.equal(axis.gaps[axis.gaps.length - 1], 0);
  for (let index = 1; index < axis.dates.length; index += 1) {
    assert.equal(axis.positions[index], axis.positions[index - 1]! + axis.gaps[index - 1]!);
  }
  assert.ok(axis.gaps[2]! > axis.gaps[0]!, 'longer local gaps expand logarithmically');
  assert.equal(axis.at(axis.dates[2]!), axis.at(axis.dates[2]!));
  assert.equal(buildResumeTimeAxis(dates, 'desc').dates[0], axis.dates[axis.dates.length - 1]);
});

test('resume entries share the same date rows and duration bars use bounded local log heights', () => {
  const lanes: ResumeLane[] = [
    { key: 'experience', label: '历练', entries: [
      entry('single', '2015/4/15'),
      entry('month', '2015/4/15', '2015/5/15'),
      entry('years', '2015/4/15', '2020/6/29'),
    ] },
    { key: 'thought', label: '想法', entries: [entry('same-day', '2015/4/15', '2015/12/4')] },
  ];
  const timeline = buildResumeTimeline(lanes);
  const byId = new Map(timeline.items.map(item => [item.entry.id, item]));
  assert.equal(byId.get('single')!.top, byId.get('same-day')!.top, 'the same date maps to one shared axis row');
  assert.equal(byId.get('single')!.barHeight, RESUME_NODE_MIN_HEIGHT);
  assert.ok(byId.get('month')!.barHeight > RESUME_NODE_MIN_HEIGHT);
  assert.ok(byId.get('years')!.barHeight >= byId.get('month')!.barHeight);
  assert.ok(byId.get('years')!.barHeight <= RESUME_NODE_MAX_HEIGHT);
});

test('reversed order flips the axis while keeping duration bars unchanged', () => {
  const lanes: ResumeLane[] = [
    { key: 'thought', label: '想法', entries: [entry('range', '2017/8/10', '2020/6')] },
  ];
  const asc = buildResumeTimeline(lanes, 'asc').items[0]!;
  const desc = buildResumeTimeline(lanes, 'desc').items[0]!;
  assert.equal(desc.top, 0, 'the latest date is on top in descending order');
  assert.equal(desc.firstDate, '2020/6');
  assert.equal(desc.lastDate, '2017/8/10');
  assert.equal(desc.barHeight, asc.barHeight);
  assert.equal(asc.firstDate, '2017/8/10');
});

test('overlapping entries in one lane use separate sub-lanes while disjoint entries reuse slots', () => {
  const lanes: ResumeLane[] = [
    { key: 'experience', label: '历练', entries: [
      entry('outer', '2015/4/15', '2015/12/4'),
      entry('inner', '2015/7/1'),
      entry('later', '2016/1/18', '2017/2/8'),
    ] },
  ];
  const items = new Map(buildResumeTimeline(lanes).items.map(item => [item.entry.id, item]));
  assert.equal(items.get('outer')!.slot, 0);
  assert.equal(items.get('inner')!.slot, 1);
  assert.equal(items.get('outer')!.slots, 2);
  assert.equal(items.get('later')!.slot, 0);
  assert.equal(items.get('later')!.slots, 1);
});
