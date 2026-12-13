import { test } from 'node:test';
import assert from 'node:assert/strict';
import { viewAfterProjectChange } from '../src/navigation.ts';

test('picking a project opens its home', () => {
  assert.equal(viewAfterProjectChange('library', 'p1'), 'project');
  assert.equal(viewAfterProjectChange('project', 'p2'), 'project');
});

test('leaving a project from its home goes to the Library, as a reload would', () => {
  assert.equal(viewAfterProjectChange('project', ''), 'library');
});

test('leaving a project from any other section stays there', () => {
  for (const view of ['library', 'inbox', 'queue', 'graph', 'decisions', 'reports', 'activity', 'reviews']) {
    assert.equal(viewAfterProjectChange(view, ''), view);
  }
});
