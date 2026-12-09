"""Authenticated, read-only loopback gateway for optional Netdata monitoring."""
import http.client
from urllib.parse import urlsplit


def serve(request,auth):
    if auth is None or not auth.session(request.cookie_token()):
        request.send_response(302);request.send_header('Location','/settings');request.end_headers();return
    if urlsplit(request.path).path in ('/monitor','/monitor/'):
        request.send_response(302);request.send_header('Location','/monitor/v3/');request.end_headers();return
    connection=http.client.HTTPConnection('127.0.0.1',19999,timeout=10)
    started=False
    try:
        # Fixed loopback destination; never forward DMR cookies or credentials.
        connection.request('GET',request.path[len('/monitor'):],headers={'Accept-Encoding':'identity'})
        response=connection.getresponse()
        request.send_response(response.status)
        for name in ('Content-Type','Content-Encoding','Content-Length'):
            value=response.getheader(name)
            if value is not None:request.send_header(name,value)
        location=response.getheader('Location')
        if location:
            parsed=urlsplit(location)
            if parsed.hostname in ('127.0.0.1','localhost'):location='/monitor'+parsed.path+('?' + parsed.query if parsed.query else '')
            elif location.startswith('/') and not location.startswith('//'):location='/monitor'+location
            request.send_header('Location',location)
        request.send_header('Cache-Control','no-store')
        request.send_header('X-Frame-Options','SAMEORIGIN')
        request.send_header('Connection','close');request.close_connection=True
        request.end_headers();started=True
        while block:=response.read(65536):request.wfile.write(block)
    except (OSError,http.client.HTTPException):
        if not started:return request.json_response({'error':'系统监控尚未启用或暂时不可用'},503)
        request.close_connection=True
    finally:connection.close()
