import assert from 'node:assert/strict';
import { test } from 'node:test';
import { effectScope } from 'vue';
import { createUiBooleanPreferences } from '../src/utils/uiBooleanPreference.ts';

function memoryStorage() {
  const values = new Map<string, string>();
  return { values, getItem: (key: string) => values.get(key) ?? null,
    setItem: (key: string, value: string) => { values.set(key, value); } };
}

test('editors share manual expansion, and new page instances restore it', () => {
  const storage = memoryStorage(), usePreference = createUiBooleanPreferences(storage);
  const first = usePreference('owner-2');
  assert.equal(first.value, false);
  assert.equal(storage.values.size, 0, 'initialization must not overwrite user preferences');
  first.value = true;
  assert.equal(usePreference('owner-2'), first);
  assert.equal(createUiBooleanPreferences(storage)('owner-2').value, true);
  assert.equal(usePreference('owner-3').value, false);
  first.value = false;
  assert.equal(createUiBooleanPreferences(storage)('owner-2').value, false);
});

test('persistence survives disposal of the first editor component scope', () => {
  const storage = memoryStorage(), usePreference = createUiBooleanPreferences(storage);
  const scope = effectScope();
  const first = scope.run(() => usePreference('properties'))!;
  first.value = true;
  scope.stop();
  usePreference('properties').value = false;
  assert.equal(storage.getItem('properties'), '0');
  usePreference('properties').value = true;
  assert.equal(storage.getItem('properties'), '1');
});

test('invalid or unavailable browser storage does not prevent manual toggling', () => {
  const storage = memoryStorage();
  storage.setItem('properties', 'invalid');
  assert.equal(createUiBooleanPreferences(storage)('properties', true).value, true);
  const unavailable = createUiBooleanPreferences({ getItem() { throw Error('blocked'); }, setItem() { throw Error('blocked'); } });
  const preference = unavailable('properties');
  preference.value = true;
  assert.equal(unavailable('properties').value, true);
});
