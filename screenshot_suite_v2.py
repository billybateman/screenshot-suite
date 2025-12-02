
#!/usr/bin/env python3
"""Screenshot Suite v2 - main entrypoint

Features implemented:
- Playwright / Selenium / Autoscroll capture
- CLI with argparse
- Environment config (.env support)
- DB save helpers, webhook, batch, crawler
- Redis enqueue helpers (RQ)
- Prometheus metrics and structured logging
"""

import os, sys, time, base64, json, argparse, logging
from typing import List, Optional
from dotenv import load_dotenv

load_dotenv()

# Config via env
DB_TYPE = os.getenv('DB_TYPE', 'none')
POSTGRES_CONN = os.getenv('POSTGRES_CONN', '')
MYSQL_HOST = os.getenv('MYSQL_HOST', 'localhost')
MYSQL_USER = os.getenv('MYSQL_USER', 'root')
MYSQL_PASSWORD = os.getenv('MYSQL_PASSWORD', '')
MYSQL_DB = os.getenv('MYSQL_DB', 'screenshots')
WEBHOOK_URL = os.getenv('WEBHOOK_URL', '')
REDIS_URL = os.getenv('REDIS_URL', 'redis://localhost:6379/0')
SENTRY_DSN = os.getenv('SENTRY_DSN', '')

# Logging
logging.basicConfig(level=os.getenv('LOG_LEVEL','INFO'), format='%(asctime)s %(levelname)s %(message)s')
logger = logging.getLogger('screenshot-suite')

# Optional: Sentry init
if SENTRY_DSN:
    try:
        import sentry_sdk
        sentry_sdk.init(SENTRY_DSN)
        logger.info('Sentry enabled')
    except Exception as e:
        logger.warning('Sentry SDK not available: %s', e)

# Metrics (prometheus)
try:
    from prometheus_client import Counter, start_http_server
    CAPTURE_COUNTER = Counter('screenshot_captures_total', 'Total screenshot captures')
    start_http_server(int(os.getenv('METRICS_PORT','9100')))
except Exception:
    CAPTURE_COUNTER = None

# Playwright capture
from playwright.sync_api import sync_playwright

def screenshot_playwright(url: str, full_page: bool = True, wait: float = 1.0) -> bytes:
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=['--no-sandbox','--disable-setuid-sandbox'])
        page = browser.new_page()
        page.goto(url, wait_until='networkidle')
        time.sleep(wait)
        data = page.screenshot(full_page=full_page)
        browser.close()
        if CAPTURE_COUNTER: CAPTURE_COUNTER.inc()
        return data

# Selenium capture
def screenshot_selenium(url: str, width:int=1280, height:int=800, wait:float=1.0) -> bytes:
    from selenium import webdriver
    from selenium.webdriver.chrome.options import Options
    from selenium.webdriver.chrome.service import Service
    from webdriver_manager.chrome import ChromeDriverManager
    opts = Options()
    opts.add_argument('--headless')
    opts.add_argument('--no-sandbox')
    opts.add_argument('--disable-dev-shm-usage')
    opts.add_argument(f'--window-size={width},{height}')
    driver = webdriver.Chrome(service=Service(ChromeDriverManager().install()), options=opts)
    driver.get(url)
    time.sleep(wait)
    try:
        total_h = driver.execute_script('return document.body.parentNode.scrollHeight')
        driver.set_window_size(width, total_h)
        time.sleep(0.2)
    except Exception:
        pass
    tmp='selenium_tmp.png'
    driver.save_screenshot(tmp)
    driver.quit()
    with open(tmp,'rb') as f:
        data = f.read()
    try: os.remove(tmp)
    except: pass
    if CAPTURE_COUNTER: CAPTURE_COUNTER.inc()
    return data

# Autoscroll (playwright)
def screenshot_autoscroll(url: str, wait: float = 1.0) -> bytes:
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=['--no-sandbox','--disable-setuid-sandbox'])
        page = browser.new_page()
        page.goto(url, wait_until='networkidle')
        time.sleep(wait)
        page.evaluate("""async () => { await new Promise(resolve => { let total=0; const dist=500; const t=setInterval(()=>{ window.scrollBy(0,dist); total+=dist; if(total>=document.body.scrollHeight){ clearInterval(t); resolve(); } },150); }); }""")
        data = page.screenshot(full_page=True)
        browser.close()
        if CAPTURE_COUNTER: CAPTURE_COUNTER.inc()
        return data

# Webhook helper
import requests
def send_to_webhook(img: bytes, url: str, webhook_url: Optional[str] = None):
    webhook_url = webhook_url or WEBHOOK_URL
    if not webhook_url:
        raise RuntimeError('WEBHOOK_URL not configured')
    payload = {'url': url, 'image_base64': base64.b64encode(img).decode('utf-8')}
    r = requests.post(webhook_url, json=payload, timeout=15)
    return r.status_code, r.text

# Minimal DB helpers (only if libs installed)
def save_to_postgres(img: bytes, url: str, conn_str:Optional[str]=None):
    try:
        import psycopg2
    except Exception:
        raise RuntimeError('psycopg2 not installed')
    conn_str = conn_str or POSTGRES_CONN
    conn = psycopg2.connect(conn_str)
    cur = conn.cursor()
    cur.execute("CREATE TABLE IF NOT EXISTS webpage_screenshots (id SERIAL PRIMARY KEY, url TEXT, image_blob BYTEA, created_at TIMESTAMP DEFAULT NOW())")
    cur.execute("INSERT INTO webpage_screenshots (url,image_blob) VALUES (%s,%s)", (url, psycopg2.Binary(img)))
    conn.commit(); cur.close(); conn.close()

def save_to_mysql(img: bytes, url: str):
    try:
        import mysql.connector
    except Exception:
        raise RuntimeError('mysql-connector-python not installed')
    conn = mysql.connector.connect(host=MYSQL_HOST,user=MYSQL_USER,password=MYSQL_PASSWORD,database=MYSQL_DB)
    cur = conn.cursor()
    cur.execute("CREATE TABLE IF NOT EXISTS webpage_screenshots (id INT AUTO_INCREMENT PRIMARY KEY, url TEXT, image_blob LONGBLOB, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)")
    cur.execute("INSERT INTO webpage_screenshots (url,image_blob) VALUES (%s,%s)", (url, img))
    conn.commit(); cur.close(); conn.close()

# Simple crawl and screenshot map
from urllib.parse import urljoin, urlparse
from bs4 import BeautifulSoup
def crawl_and_screenshot(start_url: str, max_pages:int=20, method:str='autoscroll'):
    visited=set(); to_visit=[start_url]; result={}
    while to_visit and len(visited)<max_pages:
        u = to_visit.pop(0)
        if u in visited: continue
        visited.add(u)
        try:
            if method=='playwright': img = screenshot_playwright(u)
            elif method=='selenium': img = screenshot_selenium(u)
            else: img = screenshot_autoscroll(u)
            result[u] = {'image_base64': base64.b64encode(img).decode('utf-8')}
            # fetch links
            r = requests.get(u, timeout=6)
            soup = BeautifulSoup(r.text,'html.parser')
            for a in soup.find_all('a',href=True):
                href = urljoin(u, a['href'])
                p = urlparse(href)
                if p.scheme.startswith('http') and p.netloc==urlparse(start_url).netloc and href not in visited:
                    to_visit.append(href)
        except Exception as e:
            result[u] = {'error': str(e)}
    return {'start_url': start_url, 'map': result}

# Unified capture_and_store
def capture_and_store(url: str, method:str='playwright', save_path:Optional[str]=None, store_db:bool=False, webhook:Optional[str]=None):
    if method=='playwright': img = screenshot_playwright(url)
    elif method=='selenium': img = screenshot_selenium(url)
    elif method=='autoscroll': img = screenshot_autoscroll(url)
    else: raise ValueError('Unknown method')
    if save_path:
        with open(save_path,'wb') as f: f.write(img)
    if store_db and DB_TYPE=='postgres': save_to_postgres(img, url)
    if store_db and DB_TYPE=='mysql': save_to_mysql(img, url)
    if webhook or WEBHOOK_URL: 
        try: send_to_webhook(img, url, webhook)
        except Exception as e: logger.warning('webhook send failed: %s', e)
    return img

# Redis enqueue helpers (RQ)
def get_queue():
    import redis as _redis
    from rq import Queue as _Queue
    r = _redis.from_url(REDIS_URL)
    return _Queue(connection=r)

def enqueue_screenshot(url: str, method:str='playwright'):
    q = get_queue()
    return q.enqueue(capture_and_store, url, method)

# CLI
def build_cli():
    p = argparse.ArgumentParser(description='Screenshot Suite v2')
    p.add_argument('--url', help='URL to capture')
    p.add_argument('--mode', choices=['playwright','selenium','autoscroll'], default='playwright')
    p.add_argument('--save', help='Save to file')
    p.add_argument('--db', action='store_true', help='Save to configured DB')
    p.add_argument('--webhook', help='Send to webhook URL (overrides env)')
    p.add_argument('--enqueue', action='store_true', help='Enqueue job to redis RQ')
    p.add_argument('--crawl', action='store_true', help='Crawl start URL and screenshot site map')
    p.add_argument('--batch-file', help='Path to newline-delimited list of URLs to process in batch')
    return p.parse_args()

if __name__=='__main__':
    args = build_cli()
    if args.batch_file:
        with open(args.batch_file) as f:
            urls=[l.strip() for l in f if l.strip()]
        out = []
        for u in urls:
            try:
                img = capture_and_store(u, method=args.mode, save_path=None, store_db=args.db)
                out.append({'url':u,'status':'ok','size':len(img)})
            except Exception as e:
                out.append({'url':u,'status':'error','error':str(e)})
        print(json.dumps(out, indent=2))
        sys.exit(0)
    if args.crawl and args.url:
        m = crawl_and_screenshot(args.url, method=args.mode)
        open('screenshot_map.json','w').write(json.dumps(m))
        print('Wrote screenshot_map.json')
        sys.exit(0)
    if args.enqueue and args.url:
        job = enqueue_screenshot(args.url, method=args.mode)
        print('Enqueued job id', job.id)
        sys.exit(0)
    if args.url:
        img = capture_and_store(args.url, method=args.mode, save_path=args.save, store_db=args.db, webhook=args.webhook)
        print('Captured', len(img), 'bytes')
        sys.exit(0)
    print('No action. See --help')
