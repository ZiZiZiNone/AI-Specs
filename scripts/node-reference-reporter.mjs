import { tap } from 'node:test/reporters';

async function* verifyCases(events) {
  let passed = false;
  let previousDepth = -1;
  for await (const event of events) {
    if (event.type === 'test:pass' || event.type === 'test:fail') {
      const { column, details, file, line, name, nesting, skip, todo } = event.data;
      // Results arrive child-first; a group is not evidence that any child ran.
      const leaf = previousDepth <= nesting;
      const fileWrapper = nesting === 0 && name === file && line === 1 && column === 1;
      if (event.type === 'test:pass' && leaf && !fileWrapper && !skip && !todo && details?.type !== 'suite') {
        passed = true;
      }
      previousDepth = nesting;
    }
    yield event;
  }
  if (!passed) {
    process.exitCode = 1;
    yield { type: 'test:diagnostic', data: { nesting: 0, message: '没有实际执行并通过的 Node 参考测试用例' } };
  }
}

export default async function* report(events) {
  yield* tap(verifyCases(events));
}
