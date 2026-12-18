"""Run with Python 3 and Selenium 4. Uses the public program listing; no login needed."""
import csv, json, time, string, sys
from pathlib import Path

def export(folder):
    rows=[]
    for file in sorted(folder.glob('*.json')):
        rows.extend(json.loads(file.read_text()))
    if not rows: return
    keys=list(dict.fromkeys(k for row in rows for k in row))
    with (folder/'programs.csv').open('w',newline='',encoding='utf-8-sig') as f:
        w=csv.DictWriter(f,fieldnames=keys)
        w.writeheader()
        for row in rows:
            w.writerow({k:("'"+v if v.lstrip().startswith(('=','+','-','@')) else v) for k,v in row.items()})
    print(len(rows),'rows in',folder/'programs.csv')

def scrape(driver,folder):
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support.ui import Select,WebDriverWait
    from selenium.webdriver.support import expected_conditions as EC
    wait=WebDriverWait(driver,60)
    table=(By.CSS_SELECTOR,"table[id$='grdEduProgList']")
    def grid(): return wait.until(EC.visibility_of_element_located(table))
    def selector(s):
        a=grid().find_elements(By.CSS_SELECTOR,"select[id$='"+s+"']")
        return Select(a[0]) if a else None
    def change(action):
        old=grid()
        time.sleep(2)
        action()
        wait.until(EC.staleness_of(old))
        grid()
    def index():
        return {a.text.strip():a for a in driver.find_elements(By.CSS_SELECTOR,'tr a') if len(a.text.strip())==1 and a.find_elements(By.XPATH,'./ancestor::tr[1][count(.//a[string-length(normalize-space())=1])>25]')}
    grid()
    chars=list(index())
    if chars:
        nav=next(iter(index().values())).find_element(By.XPATH,'./ancestor::tr[1]')
        chars=list(dict.fromkeys(c for c in nav.text if not c.isspace()))
    if not chars: raise RuntimeError('Open Program Listing with the alphabet visible.')
    manifest=folder/'index.txt'
    if manifest.exists(): chars=manifest.read_text().splitlines()
    else: manifest.write_text('\n'.join(chars))
    for char in chars:
        prefix=str(ord(char))+'_'
        done=folder/(prefix+'done')
        if done.exists(): continue
        link=index().get(char)
        if not link and (char!=chars[0] or not index()):
            raise RuntimeError('Cannot select '+char+'. Check the alphabet navigation.')
        print('Opening',char,flush=True)
        if link: change(link.click)
        size=selector('ddlPagerRows')
        if size and size.first_selected_option.text!='100':
            change(lambda:size.select_by_visible_text('100'))
        pages=selector('ddlPageSelector')
        total=len(pages.options) if pages else 1
        for page in range(1,total+1):
            file=folder/(prefix+str(page).zfill(5)+'.json')
            if file.exists(): continue
            pages=selector('ddlPageSelector')
            if pages and pages.first_selected_option.text!=str(page):
                change(lambda:pages.select_by_visible_text(str(page)))
            pages=selector('ddlPageSelector')
            if (pages and pages.first_selected_option.text!=str(page)) or (not pages and total>1):
                raise RuntimeError('Page changed unexpectedly')
            cells=driver.execute_script("""return Array.from(arguments[0].rows,r=>Array.from(r.cells,c=>c.innerText.trim()))""",grid())
            header=next(r for r in cells if r and r[0]=='Program Name')
            rows=[dict(zip(header,r),initial=char,page=str(page)) for r in cells[cells.index(header)+1:] if len(r)==len(header) and r!=header]
            if not rows: raise RuntimeError('No rows, check the browser')
            tmp=file.with_suffix('.tmp')
            tmp.write_text(json.dumps(rows,ensure_ascii=False))
            tmp.replace(file)
            print(char,page,'/',total,len(rows),'rows',flush=True)
        done.touch()

if __name__=='__main__':
    folder=Path('dc_programs')
    folder.mkdir(exist_ok=True)
    if '--export' not in sys.argv:
        from selenium import webdriver
        driver=webdriver.Chrome()
        try:
            driver.get('https://www.dcnetworks.org/vosnet/drills/program/eduprogdrill.aspx?qlink=1&session=progdetail')
            input('On the public Program Listing page, leave the default punctuation tab selected. Press Return here when the alphabet appears. ')
            scrape(driver,folder)
        finally:
            export(folder)
            driver.quit()
    else: export(folder)
