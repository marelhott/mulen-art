const UPSTREAM_ORIGIN = 'https://mailhospodarsky--i.modal.run';
const UPSTREAM_HOST = 'mailhospodarsky--i.modal.run';
const PUBLIC_HOST = 'art-nano.app';

export default {
  async fetch(request) {
    const url = new URL(request.url);

    // Canonicalize www -> apex so cookies & localStorage stay on one origin
    if (url.hostname === 'www.' + PUBLIC_HOST) {
      url.hostname = PUBLIC_HOST;
      return Response.redirect(url.toString(), 301);
    }

    const upstreamUrl = new URL(url.pathname + url.search, UPSTREAM_ORIGIN);

    const headers = new Headers(request.headers);
    headers.set('Host', UPSTREAM_HOST);
    headers.set('X-Forwarded-Host', url.host);
    headers.set('X-Forwarded-Proto', 'https');
    const clientIp = request.headers.get('CF-Connecting-IP');
    if (clientIp) {
      headers.set('X-Forwarded-For', clientIp);
    }

    // Rewrite Origin / Referer if present so same-origin checks succeed
    const origin = headers.get('Origin');
    if (origin && origin.includes(PUBLIC_HOST)) {
      headers.set('Origin', UPSTREAM_ORIGIN);
    }
    const referer = headers.get('Referer');
    if (referer && referer.includes(PUBLIC_HOST)) {
      headers.set('Referer', referer.replace('https://' + PUBLIC_HOST, UPSTREAM_ORIGIN));
    }

    const init = {
      method: request.method,
      headers,
      redirect: 'manual',
    };
    if (request.method !== 'GET' && request.method !== 'HEAD') {
      init.body = request.body;
    }

    const upstreamResp = await fetch(upstreamUrl.toString(), init);

    const respHeaders = new Headers(upstreamResp.headers);
    const location = respHeaders.get('Location');
    if (location) {
      respHeaders.set(
        'Location',
        location.replace(/^https:\/\/mailhospodarsky--i(?:\.us-east)?\.modal\.run/i, 'https://' + PUBLIC_HOST)
      );
    }

    return new Response(upstreamResp.body, {
      status: upstreamResp.status,
      statusText: upstreamResp.statusText,
      headers: respHeaders,
    });
  },
};
