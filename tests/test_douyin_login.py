import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from patchright.async_api import async_playwright, TimeoutError as PlaywrightTimeoutError

from uploader.douyin_uploader import main as douyin


PNG = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII='


class DouyinLoginTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.runtime = await async_playwright().start()
        self.browser = await self.runtime.chromium.launch(headless=True, channel='chromium')
        self.context = await self.browser.new_context()
        self.page = await self.context.new_page()
        self.payload = {'status_code': 8}
        self.api_status = 200
        self.api_calls = 0
        self.html = f'<div id="animate_qrcode_container"><img src="{PNG}"></div>'
        await self.context.route('**/*', self.route)
        self.directory = tempfile.TemporaryDirectory()
        self.account = Path(self.directory.name) / 'login_probe.json'

    async def asyncTearDown(self):
        await self.browser.close()
        await self.runtime.stop()
        self.directory.cleanup()

    async def route(self, route):
        if '/slow-resource' in route.request.url:
            return  # Leave this request pending until the context closes.
        if '/web/api/media/user/info/' in route.request.url:
            self.api_calls += 1
            if isinstance(self.payload, str):
                await route.fulfill(status=self.api_status, body=self.payload)
            else:
                await route.fulfill(status=self.api_status, json=self.payload)
        else:
            await route.fulfill(content_type='text/html; charset=utf-8', body=self.html)

    async def open(self):
        await self.page.goto('https://creator.douyin.com/', wait_until='domcontentloaded')

    async def test_new_qr_without_scan_tab(self):
        await self.open()
        self.assertEqual(await douyin._extract_douyin_qrcode_src(self.page, timeout=1000), PNG)

    async def test_scan_tab_click_and_delayed_src(self):
        self.html = f'''<button onclick="this.insertAdjacentHTML('afterend',
            '<div id=animate_qrcode_container><img></div>');
            setTimeout(() => document.querySelector('img').src = '{PNG}', 20)">扫码登录</button>'''
        await self.open()
        self.assertEqual(await douyin._extract_douyin_qrcode_src(self.page, timeout=1000), PNG)

    async def test_legacy_qr_selectors(self):
        for html in (
            f'<div class="animate_qrcode_container-v2"><img src="{PNG}"></div>',
            f'<div class="scan_qrcode_login_content-v1"><img src="{PNG}"></div>',
            f'<img aria-label="二维码" src="{PNG}">',
        ):
            with self.subTest(html=html):
                await self.page.set_content(html)
                self.assertEqual(await douyin._extract_douyin_qrcode_src(self.page, timeout=1000), PNG)

    async def test_missing_qr_times_out_instead_of_headless_fallback(self):
        await self.page.set_content('<p>登录组件未就绪</p>')
        with self.assertRaises(PlaywrightTimeoutError):
            await douyin._extract_douyin_qrcode_src(self.page, timeout=50)

    async def test_refresh_does_not_return_expired_src(self):
        await self.open()
        with self.assertRaises(PlaywrightTimeoutError):
            await douyin._extract_douyin_qrcode_src(self.page, previous_src=PNG, timeout=50)
        new_src = PNG + '#new'
        await self.page.locator('img').evaluate('(img, src) => img.src = src', new_src)
        self.assertEqual(await douyin._extract_douyin_qrcode_src(self.page, previous_src=PNG, timeout=1000), new_src)

    async def test_qr_saved_as_png_and_callback_receives_path(self):
        await self.open()
        callback = AsyncMock()
        with patch.object(douyin, 'decode_qrcode_from_path', return_value=None):
            result = await douyin._save_douyin_qrcode(self.page, str(self.account), qrcode_callback=callback)
        self.assertTrue(Path(result['image_path']).read_bytes().startswith(b'\x89PNG\r\n\x1a\n'))
        self.assertEqual(callback.call_args.args[0]['image_path'], result['image_path'])

    async def test_only_api_success_confirms_login_even_without_redirect(self):
        await self.open()
        self.payload = {'status_code': 0}
        result = await douyin._wait_for_douyin_login(self.page, str(self.account), {}, poll_interval=0.1, max_checks=10)
        self.assertTrue(result['success'])
        self.assertEqual(self.page.url, 'https://creator.douyin.com/')

    async def test_redirect_and_session_cookie_do_not_override_api_failure(self):
        await self.context.add_cookies([{'name': 'sessionid', 'value': 'test', 'url': 'https://creator.douyin.com/'}])
        await self.page.goto('https://creator.douyin.com/creator-micro/home', wait_until='domcontentloaded')
        result = await douyin._wait_for_douyin_login(self.page, str(self.account), {}, poll_interval=0.05, max_checks=1)
        self.assertFalse(result['success'])
        self.assertEqual(result['status'], 'timeout')
        self.assertGreater(self.api_calls, 0)

    async def test_api_errors_fail_closed(self):
        await self.open()
        for payload, status in [({}, 200), ({'status_code': False}, 200), ({'status_code': '0'}, 200), ('<html>验证</html>', 200), ({'status_code': 0}, 403)]:
            with self.subTest(payload=payload, status=status):
                self.payload, self.api_status = payload, status
                self.assertFalse(await douyin._is_douyin_login_completed(self.page))

    def runtime_patch(self):
        playwright = MagicMock()
        playwright.chromium.launch = AsyncMock(return_value=self.browser)
        manager = MagicMock()
        manager.__aenter__ = AsyncMock(return_value=playwright)
        manager.__aexit__ = AsyncMock(return_value=False)
        return patch.object(douyin, 'async_playwright', return_value=manager)

    async def generate(self):
        with (
            self.runtime_patch(),
            patch.object(self.browser, 'new_context', AsyncMock(return_value=self.context)),
            patch.object(douyin, 'decode_qrcode_from_path', return_value=None),
        ):
            return await douyin.douyin_cookie_gen(str(self.account), headless=True, poll_interval=0.1, max_checks=2)

    async def test_success_persists_storage_state_after_api_confirmation(self):
        self.payload = {'status_code': 0}
        await self.context.add_cookies([{'name': 'auth_fixture', 'value': 'verified', 'url': 'https://creator.douyin.com/'}])
        result = await self.generate()
        self.assertTrue(result['success'])
        state = json.loads(self.account.read_text())
        self.assertIn('auth_fixture', [cookie['name'] for cookie in state['cookies']])
        self.assertGreater(self.api_calls, 0)
        self.assertFalse(list(self.account.parent.glob('*.png')))

    async def test_pending_resource_does_not_block_login_navigation(self):
        self.html += '<img src="/slow-resource">'
        self.payload = {'status_code': 0}
        result = await self.generate()
        self.assertTrue(result['success'])
        self.assertTrue(self.account.exists())

    async def test_hung_api_is_bounded_by_login_deadline(self):
        await self.open()
        async def hung_api(page):
            await asyncio.Event().wait()
        with patch.object(douyin, '_is_douyin_login_completed', hung_api):
            result = await douyin._wait_for_douyin_login(
                self.page, str(self.account), {}, poll_interval=0.05, max_checks=1,
            )
        self.assertEqual(result['status'], 'timeout')

    async def test_failed_login_preserves_existing_account(self):
        self.account.write_text('existing account')
        result = await self.generate()
        self.assertEqual(result['status'], 'timeout')
        self.assertEqual(self.account.read_text(), 'existing account')
        self.assertFalse(list(self.account.parent.glob('*.png')))

    async def test_storage_failure_is_not_reported_as_success(self):
        self.payload = {'status_code': 0}
        with patch.object(self.context, 'storage_state', AsyncMock(side_effect=OSError('disk full'))):
            result = await self.generate()
        self.assertFalse(result['success'])
        self.assertIn('disk full', result['message'])

    async def test_cookie_check_uses_same_api_contract(self):
        self.account.write_text('{}')
        self.payload = {'status_code': 0}
        with self.runtime_patch(), patch.object(self.browser, 'new_context', AsyncMock(return_value=self.context)):
            self.assertTrue(await douyin.cookie_auth(str(self.account)))
        self.assertGreater(self.api_calls, 0)


if __name__ == '__main__':
    unittest.main()
