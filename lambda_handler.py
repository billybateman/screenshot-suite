
import json, base64
from screenshot_suite_v2 import capture_and_store

def handler(event, context):
    # expects querystring 'url' or JSON body with url
    url = None
    if 'queryStringParameters' in event and event['queryStringParameters']:
        url = event['queryStringParameters'].get('url')
    if not url and event.get('body'):
        try:
            body = json.loads(event['body'])
            url = body.get('url')
        except Exception:
            pass
    if not url:
        return {'statusCode':400, 'body': json.dumps({'error':'url required'})}
    img = capture_and_store(url, method='playwright')
    return {'statusCode':200, 'body': json.dumps({'image_base64': base64.b64encode(img).decode('utf-8')})}
