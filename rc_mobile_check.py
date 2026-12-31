"""Show the last 4 digits of the mobile number linked to YOUR OWN RC.

Install:  pip install streamlit selenium
Run:      streamlit run rc_mobile_check.py
Deploy:   Render web service using the Dockerfile. Set APP_PASSWORD there.
"""
import os
import re
import time
import urllib.error
import urllib.request

import streamlit as st
from selenium import webdriver
from selenium.common.exceptions import (ElementNotInteractableException,
                                        StaleElementReferenceException,
                                        TimeoutException, WebDriverException)
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

URL = "https://vahan.parivahan.gov.in/vahanservice/vahan/ui/statevalidation/homepage.xhtml"
MASKED = re.compile(r"[Xx*•]{2}[Xx*• -]*(\d{4})(?!\d)")


def lower(expr):
    return f"translate({expr},'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz')"


def settle(driver):
    """Return as soon as the page's AJAX is idle, instead of sleeping a fixed time."""
    time.sleep(0.15)  # give the request a moment to start
    try:
        WebDriverWait(driver, 15, poll_frequency=0.1).until(lambda d: d.execute_script(
            "return document.readyState !== 'loading'"
            " && (!window.jQuery || jQuery.active === 0)"
            " && (!window.PrimeFaces || PrimeFaces.ajax.Queue.isEmpty())"))
    except TimeoutException:
        pass


def close_popup(driver, timeout=6):
    """Close the 'Update Your Mobile Number' notice if it appears."""
    xpath = ("//div[contains(@class,'ui-dialog') or contains(@class,'modal')]"
             "//*[normalize-space(.)='Close' or contains(@class,'ui-dialog-titlebar-close')]")

    def visible(d):
        return next((e for e in d.find_elements(By.XPATH, xpath) if e.is_displayed()), False)

    wait = WebDriverWait(driver, timeout, poll_frequency=0.2,
                         ignored_exceptions=[StaleElementReferenceException])
    try:
        button = wait.until(visible)
        driver.execute_script("arguments[0].click();", button)
        wait.until(lambda d: not visible(d))
    except TimeoutException:
        pass


def type_registration(driver, reg_no):
    """Type the number, closing any popup that still blocks the box."""
    xpath = "(//input[@type='text' and not(@readonly)])[1]"
    for attempt in range(3):
        try:
            box = WebDriverWait(driver, 30).until(EC.element_to_be_clickable((By.XPATH, xpath)))
            box.clear()
            box.send_keys(reg_no)
            return box
        except (ElementNotInteractableException, StaleElementReferenceException):
            if attempt == 2:
                raise
            close_popup(driver, 3)


def click(driver, xpath, timeout=20):
    """Wait for an element and click it (JS click avoids overlay problems)."""
    el = WebDriverWait(driver, timeout, poll_frequency=0.1).until(EC.element_to_be_clickable((By.XPATH, xpath)))
    driver.execute_script("arguments[0].scrollIntoView({block:'center'}); arguments[0].click();", el)
    settle(driver)


def try_click(driver, xpath, timeout=5):
    try:
        click(driver, xpath, timeout)
        return True
    except TimeoutException:
        return False


def click_visible_text(driver, text, timeout=25):
    """Click the visible item showing `text`, even if it is nested in child tags."""
    nbsp_free = "translate(normalize-space(.),'\u00a0',' ')"
    match = f"contains({lower(nbsp_free)},'{text.lower()}')"
    xpath = f"//body//*[{match} and not(*[{match}]) and not(self::script)]"

    def visible(d):
        return next((e for e in d.find_elements(By.XPATH, xpath) if e.is_displayed()), False)

    wait = WebDriverWait(driver, timeout, poll_frequency=0.1, ignored_exceptions=[StaleElementReferenceException])
    el = wait.until(visible)
    # Prefer the real link around the text; a tile's link may be the icon just before it.
    links = (el.find_elements(By.XPATH, "./ancestor-or-self::*[self::a or self::button or @onclick][1]")
             or el.find_elements(By.XPATH, "./preceding::a[1]"))
    target = links[0] if links else el
    driver.execute_script("arguments[0].scrollIntoView({block:'center'});", target)
    try:
        target.click()
    except WebDriverException:
        driver.execute_script("arguments[0].click();", target)
    settle(driver)


def find_last4(driver):
    """Return the last 4 digits from a masked number on a line that mentions 'mobile'."""
    lines = driver.find_element(By.TAG_NAME, "body").text.splitlines()
    for i, line in enumerate(lines):
        if "mobile" in line.lower():
            match = MASKED.search(" ".join(lines[i:i + 2]))
            if match:
                return match.group(1)
    for box in driver.find_elements(By.TAG_NAME, "input"):
        hint = f"{box.get_attribute('id')} {box.get_attribute('name')}".lower()
        match = MASKED.search(box.get_attribute("value") or "")
        if match and "aadh" not in hint and box.is_displayed():
            return match.group(1)
    return None


def run(driver, reg_no, chassis, status):
    status.write("Opening Vahan portal")
    driver.get(URL)
    wait = WebDriverWait(driver, 30)

    close_popup(driver)
    box = type_registration(driver, reg_no)

    status.write("Waiting for the portal to detect the state")
    box.send_keys(Keys.TAB)  # leaving the field triggers auto-detection
    settle(driver)

    popup_proceed = "//div[contains(@class,'ui-dialog') and contains(@style,'visibility: visible')]//*[self::button or self::a][contains(.,'Proceed')]"
    if not try_click(driver, popup_proceed, 0.5):
        try_click(driver, "//div[contains(@class,'ui-chkbox-box') and not(contains(@class,'ui-state-active'))]", 1)
        click(driver, "//button[contains(.,'Proceed')]")
        try_click(driver, popup_proceed, 8)

    status.write("Opening Change of Address (State Series)")
    click_visible_text(driver, "RC Related Services")
    click_visible_text(driver, "State Series")

    status.write("Verifying chassis number")
    chassis_box = wait.until(EC.visibility_of_element_located(
        (By.XPATH, "//*[contains(text(),'Chassis Number')]/following::input[@type='text'][1]")))
    chassis_box.send_keys(chassis)
    click(driver, f"//button[contains({lower('.')},'verify details')]")

    status.write("Choosing Using Mobile OTP")
    click_visible_text(driver, "Using Mobile OTP")
    try:
        last4 = WebDriverWait(driver, 15, poll_frequency=0.2, ignored_exceptions=[StaleElementReferenceException]).until(find_last4)
    except TimeoutException:
        last4 = None
    return last4


def make_driver():
    """Headless Chrome: no window, works on a server."""
    options = webdriver.ChromeOptions()
    options.page_load_strategy = "eager"  # don't wait for every image to load
    for flag in ("--headless=new", "--no-sandbox", "--disable-dev-shm-usage",
                 "--disable-gpu", "--window-size=1400,1000"):
        options.add_argument(flag)
    service = None
    if os.path.exists("/usr/bin/chromium"):  # inside the Docker image
        options.binary_location = "/usr/bin/chromium"
        service = Service("/usr/bin/chromedriver")
    driver = webdriver.Chrome(options=options, service=service)
    driver.set_page_load_timeout(60)  # fail with a clear error instead of hanging
    # Skip downloads the script never reads.
    driver.execute_cdp_cmd("Network.enable", {})
    driver.execute_cdp_cmd("Network.setBlockedURLs", {"urls": [
        "*.png*", "*.jpg*", "*.jpeg*", "*.gif*", "*.woff*", "*.ttf*"]})
    return driver


st.set_page_config(page_title="RC mobile check", page_icon="🚗")
st.markdown("""<style>
.block-container {max-width: 640px; padding-top: 3rem;}
.plate {display:inline-block; background:#fff; color:#111; border:3px solid #111;
        border-radius:8px; padding:4px 18px; font:700 1.6rem monospace; letter-spacing:3px;}
.result {border:1px solid #8885; border-radius:12px; padding:24px; text-align:center;}
.digits {font-size:3rem; font-weight:700; letter-spacing:4px; margin-top:8px;}
</style>""", unsafe_allow_html=True)

st.title("Which mobile is linked to my RC?")
st.write("Enter your vehicle's details to see the last 4 digits that Vahan has on record.")

password = os.environ.get("APP_PASSWORD")
with st.form("lookup"):
    left, right = st.columns([3, 2])
    reg_no = left.text_input("Registration number", placeholder="MH01AB1234")
    chassis = right.text_input("Chassis (last 5)", max_chars=5, placeholder="12345")
    entered = st.text_input("App password", type="password") if password else None
    submitted = st.form_submit_button("Check mobile number", type="primary",
                                      use_container_width=True)

if submitted:
    reg_no = re.sub(r"[^A-Za-z0-9]", "", reg_no).upper()
    chassis = chassis.strip().upper()
    if password and entered != password:
        st.error("Wrong app password.")
        st.stop()
    if not reg_no or len(chassis) != 5 or not chassis.isalnum():
        st.error("Enter the registration number and exactly 5 chassis characters.")
        st.stop()

    driver = None
    status = st.status("Checking with Vahan, this can take a minute", expanded=True)
    try:
        started = time.time()
        driver = make_driver()
        last4 = run(driver, reg_no, chassis, status)
        if last4:
            status.update(label=f"Done in {time.time() - started:.0f} seconds",
                          state="complete", expanded=False)
            st.markdown(f"""<div class="result"><div class="plate">{reg_no}</div>
<p>Chassis ending {chassis}<br>Linked mobile number</p>
<div class="digits">••••••{last4}</div></div>""", unsafe_allow_html=True)
        else:
            status.update(label="Number not found on the page", state="error")
            st.warning("The screenshot shows the last page reached.")
            st.image(driver.get_screenshot_as_png())
    except WebDriverException as exc:
        status.update(label="Stopped", state="error")
        st.error(f"A step failed ({type(exc).__name__}).")
        if isinstance(exc, TimeoutException):
            st.info("The portal may not be responding to this server. Try the connection test below.")
        if driver:
            try:
                st.image(driver.get_screenshot_as_png())
            except Exception:  # a frozen browser can't take a screenshot either
                st.caption("No screenshot available.")
    finally:
        if driver:
            driver.quit()

st.divider()
if st.button("Test Vahan connection"):
    try:
        with urllib.request.urlopen(URL, timeout=20) as response:
            st.success(f"Reachable (HTTP {response.status})")
    except urllib.error.HTTPError as exc:
        st.warning(f"The server answered, but with HTTP {exc.code}.")
    except OSError as exc:
        st.error(f"Not reachable ({exc})")
