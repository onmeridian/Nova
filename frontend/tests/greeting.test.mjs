import test from 'node:test';
import assert from 'node:assert/strict';
import { firstName, greetingFor } from '../src/utils/greeting.js';

test('greets by the hour, and treats early hours as late night', () => {
  const hello = (hour) => greetingFor({ name: 'Uday Gupta' }, { hour }).hello;
  assert.equal(hello(5), 'Good morning, Uday.');
  assert.equal(hello(12), 'Good afternoon, Uday.');
  assert.equal(hello(17), 'Good evening, Uday.');
  assert.equal(hello(22), 'Working late, Uday?');
  assert.equal(hello(2), 'Working late, Uday?');
});

test('finds a first name, or leaves it out', () => {
  assert.equal(firstName({ name: 'uday.gupta@example.test' }), 'Uday');
  assert.equal(firstName({ username: 'priya' }), 'Priya');
  assert.equal(greetingFor(null, { hour: 9 }).hello, 'Good morning.');
});

test('never repeats the last question', () => {
  for (let hour = 0; hour < 24; hour += 1) {
    let last = '';
    for (let i = 0; i < 40; i += 1) {
      const { question } = greetingFor({ name: 'A' }, { hour, last });
      assert.ok(question);
      assert.notEqual(question, last);
      last = question;
    }
  }
});
