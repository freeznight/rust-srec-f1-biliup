import unittest,threading,json
from http.server import ThreadingHTTPServer
from test_editorial_desk import EditorialTests
from editorial_web_v2 import make_handler_v2
from playwright.sync_api import sync_playwright

f=EditorialTests();f.setUp()
try:
 with ThreadingHTTPServer(("127.0.0.1",0),make_handler_v2(f.cat.path,[f.root],0,"secret",f.root/"revisions",f.fake_cover)) as server:
  port=server.server_port
  server.RequestHandlerClass=make_handler_v2(f.cat.path,[f.root],port,"secret",f.root/"revisions",f.fake_cover)
  worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
  try:
   with sync_playwright() as p:
    browser=p.chromium.launch(channel="msedge",headless=True,args=["--disable-gpu","--no-first-run","--disable-extensions"])
    try:
     context=browser.new_context()
     page=context.new_page();url=f"http://127.0.0.1:{port}/desk?batch=demo";page.goto(url)
     page.locator("[data-field=title]").fill("New browser title")
     page.locator("[data-field=note]").fill("Recover this feedback")
     page.locator("input[value=approved]").check()
     page.wait_for_timeout(1000)
     page.route("**/desk/commit",lambda route:route.fulfill(status=409,content_type="application/json",body='{"error":"synthetic loss"}'))
     page.locator("#submit").click()
     page.locator("#result.problem").wait_for(timeout=15000)
     page.reload()
     assert page.locator("[data-field=title]").input_value()=="New browser title"
     assert page.locator("[data-field=note]").input_value()=="Recover this feedback"
     page.unroute("**/desk/commit")
     page.locator("#submit").click()
     page.locator("#result.saved").wait_for(timeout=15000)
     assert page.locator("[data-field=title]").input_value()=="[Series] New browser title"
     assert f.d.items("demo")[0]["note"]=="Recover this feedback"
     assert len(f.d.submissions("demo"))==1
     page.reload()
     assert page.locator("[data-field=title]").input_value()=="[Series] New browser title"
     print("headless Edge: edit, mock submission failure, reload, retry, immutable submission verified")
    finally:browser.close()
  finally:server.shutdown();worker.join()
finally:f.doCleanups()
