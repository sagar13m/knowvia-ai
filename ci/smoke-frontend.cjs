// Execute inside the built frontend container with no external network.
const assert = require('node:assert/strict');
(async () => {
  const deadline = Date.now() + 90000;
  while (Date.now() < deadline) {
    try {
      const response = await fetch('http://127.0.0.1:3000/', { signal: AbortSignal.timeout(5000) });
      if (response.ok) {
        const html = await response.text();
        assert.ok(html.includes('Knowvia'), 'Rendered homepage lacks the Knowvia title');
        console.log('Frontend production container returned HTTP', response.status);
        return;
      }
    } catch (error) {
      // If the app has not bound its port yet, retry. Assertions must fail.
      if (error.code === 'ERR_ASSERTION') throw error;
    }
    await new Promise(resolve => setTimeout(resolve, 2000));
  }
  throw Error('Frontend production server was not healthy within 90 seconds');
})().catch(error => { console.error(error); process.exit(1); });
