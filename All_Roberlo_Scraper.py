import asyncio
import csv
import logging
from playwright.async_api import async_playwright, TimeoutError as PlaywrightTimeout
from datetime import datetime
import random

# Configure logging with UTF-8 encoding
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler(f'scraper_{datetime.now().strftime("%Y%m%d_%H%M%S")}.log', encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# Fix console encoding for Windows
import sys
if sys.platform == 'win32':
    import codecs
    sys.stdout = codecs.getwriter('utf-8')(sys.stdout.buffer, 'strict')
    sys.stderr = codecs.getwriter('utf-8')(sys.stderr.buffer, 'strict')

class RoberloScraper:
    def __init__(self):
        self.base_data = {
            'Region': 'Europe',
            'Country': 'UK_Italy_Poland',
            'Company': 'Roberlo',
            'Brand': 'Roberlo'
        }
        self.categories = {
            'Clearcoat': 'https://www.roberlo.com/en/car-refinish/products/?_product_subfield=roberlo-car-refinish&_products_category=clear-coats',
            'Primer': 'https://www.roberlo.com/en/car-refinish/products/?_product_subfield=roberlo-car-refinish&_products_category=primers-en-cr'
        }
        self.all_products = []

        # Known clearcoat product slugs (lowercase) - aim for ~13
        self.clearcoat_slugs = {
            'kronox-3700', 'kronox-3200', 'kronox-620', 'kronox-530', 'unix-550', 'unix-650',
            'unix-250', 'unix-450', 'dual-matt', 'global-6000', 'vt141-express', 'total-8',
            'headquarters-6000', 'kronox-3700'  # add duplicates if needed, or more from site
        }

        # Known primer product slugs (lowercase) - ~11-12
        self.primer_slugs = {
            'halley-uv200', 'halley-uv20', 'velox', 'multy-seal', 'multyfiller-grip',
            'versis', 'multyfiller-express', 'megax', 'repox', 'primanyl-2120',
            'bumper-color', 'primerplast'
        }

    async def random_delay(self, min_sec=2, max_sec=5):
        delay = random.uniform(min_sec, max_sec)
        logger.info(f"Waiting {delay:.2f} seconds...")
        await asyncio.sleep(delay)

    async def handle_country_selection(self, page):
        try:
            logger.info("Checking for country selection popup")
            await asyncio.sleep(3)
            welcome_heading = await page.query_selector('h1:has-text("Welcome"), h2:has-text("Welcome")')
            if welcome_heading:
                logger.info("[OK] Country selection popup detected")
                await page.wait_for_selector('select', timeout=10000)
                try:
                    await page.select_option('select', label='UK')
                    logger.info("[OK] Selected UK from dropdown")
                except:
                    await page.click('select')
                    await asyncio.sleep(1)
                    uk_option = await page.query_selector('option:has-text("UK")')
                    if uk_option:
                        await page.evaluate('(element) => element.selected = true', uk_option)
                        logger.info("[OK] Selected UK option")
                await asyncio.sleep(2)
                confirm_button = await page.query_selector('button:has-text("Confirm")')
                if confirm_button:
                    await confirm_button.click()
                    await asyncio.sleep(4)
                    try:
                        await page.wait_for_load_state('networkidle', timeout=30000)
                        logger.info("[OK] Page loaded after country selection")
                    except:
                        await asyncio.sleep(5)
            else:
                logger.info("No country selection popup found - may already be set")
        except Exception as e:
            logger.warning(f"Error handling country selection: {str(e)}")

    async def handle_cookie_consent(self, page):
        try:
            logger.info("Checking for cookie consent popup")
            await asyncio.sleep(2)
            accept_selectors = [
                'button:has-text("Accept")',
                'button:has-text("Accept all")',
                'button:has-text("OK")',
                'a:has-text("Accept")',
                '[id*="accept"]',
                '[class*="accept"]'
            ]
            for selector in accept_selectors:
                button = await page.query_selector(selector)
                if button:
                    await button.click()
                    logger.info(f"Clicked cookie consent button: {selector}")
                    await asyncio.sleep(2)
                    break
        except Exception as e:
            logger.info(f"No cookie consent popup found or already accepted: {str(e)}")

    async def scroll_page_incrementally(self, page):
        logger.info("Scrolling page incrementally (less than half viewport each time) to load all products")
        try:
            previous_count = 0
            no_new_count = 0
            max_no_new = 6

            while no_new_count < max_no_new:
                current_count = len(await page.query_selector_all('a[href*="/product/"]'))
                if current_count > previous_count:
                    no_new_count = 0
                    logger.info(f"New products loaded: {current_count}")
                else:
                    no_new_count += 1
                previous_count = current_count

                await page.evaluate("window.scrollBy(0, window.innerHeight * 0.4)")
                await asyncio.sleep(1.8)

            await asyncio.sleep(3)
            await page.evaluate("window.scrollTo(0, 0)")
            await asyncio.sleep(1)
            logger.info("Incremental scrolling completed")
        except Exception as e:
            logger.warning(f"Error during scrolling: {str(e)}")

    async def scrape_category(self, page, category_name, category_url):
        logger.info(f"Starting to scrape {category_name} category")
        logger.info(f"Navigating to: {category_url}")
        try:
            await page.goto(category_url, wait_until='load', timeout=120000)
            logger.info(f"Initial page load for {category_name}")
            await self.handle_country_selection(page)
            await self.handle_cookie_consent(page)
            await self.random_delay(3, 5)
            await page.wait_for_load_state('networkidle', timeout=60000)
            logger.info(f"Page fully loaded for {category_name}")

            # Scroll a bit to make filter section visible/loaded if needed
            await page.evaluate("window.scrollBy(0, window.innerHeight * 0.5)")
            await asyncio.sleep(2)
            logger.info("Scrolled down a bit to potentially load/reveal filters")

            # Optional: Clear filters if present
            try:
                clear_filters = await page.query_selector('a:has-text("Clear filters")')
                if clear_filters and await clear_filters.is_visible():
                    await clear_filters.click(force=True)
                    logger.info("Clicked 'Clear filters'")
                    await asyncio.sleep(3)
                    await page.wait_for_load_state('networkidle', timeout=30000)
            except Exception as e:
                logger.info(f"No need to clear filters or not found: {e}")

            # Try to ensure the category is selected by clicking the filter if visible
            filter_text = "Clear coats" if category_name == 'Clearcoat' else "Primers"
            try:
                category_filter = await page.query_selector(f'text={filter_text}')
                if category_filter and await category_filter.is_visible():
                    await category_filter.click(force=True)
                    logger.info(f"Clicked on '{filter_text}' filter")
                    await asyncio.sleep(4)
                    await page.wait_for_load_state('networkidle', timeout=30000)
                else:
                    logger.info(f"Category filter '{filter_text}' not visible - likely already applied by URL")
            except Exception as e:
                logger.warning(f"Could not interact with category filter '{filter_text}': {str(e)}")

            await self.scroll_page_incrementally(page)

            product_urls = set()
            elements = await page.query_selector_all('a[href*="/product/"]')
            logger.info(f"Found {len(elements)} potential product links before filtering")

            category_slugs = self.clearcoat_slugs if category_name == 'Clearcoat' else self.primer_slugs

            for element in elements:
                href = await element.get_attribute('href')
                if href and '/product/' in href:
                    slug = href.split('/product/')[-1].rstrip('/').lower()
                    if slug in category_slugs:
                        full_url = f"https://www.roberlo.com{href}" if href.startswith('/') else href
                        product_urls.add(full_url)

            product_urls = list(product_urls)
            logger.info(f"[SUCCESS] Found {len(product_urls)} unique {category_name} products after slug filtering")

            if len(product_urls) == 0:
                logger.warning("No products found after filtering - check slugs or page structure")
                await page.screenshot(path=f'{category_name}_no_products.png', full_page=True)

            for idx, product_url in enumerate(product_urls, 1):
                logger.info(f"Processing product {idx}/{len(product_urls)}: {product_url}")
                await self.scrape_product(page, product_url, category_name)
                await self.random_delay(3, 6)

            logger.info(f"Completed scraping {category_name} category")
        except Exception as e:
            logger.error(f"Error scraping category {category_name}: {str(e)}", exc_info=True)
            await page.screenshot(path=f'{category_name}_error.png', full_page=True)

    async def scrape_product(self, page, product_url, category):
        try:
            logger.info(f"Navigating to product page: {product_url}")
            await page.goto(product_url, wait_until='domcontentloaded', timeout=90000)
            await self.random_delay(2, 4)
            await page.wait_for_load_state('networkidle', timeout=60000)
            await page.wait_for_selector('h1', timeout=20000)

            h1_text = await page.text_content('h1')
            h1_text = h1_text.strip()
            logger.info(f"H1 text found: {h1_text}")

            product_name, product_code = self.parse_product_name(h1_text)
            logger.info(f"Parsed - Product Name: {product_name}, Product Code: {product_code}")

            await self.scroll_page_incrementally(page)

            pdf_url = await self.find_pdf_link(page)
            logger.info(f"PDF URL: {pdf_url if pdf_url else 'Not found'}")

            product_data = {
                'Region': self.base_data['Region'],
                'Country': self.base_data['Country'],
                'Category': category,
                'Company': self.base_data['Company'],
                'Brand': self.base_data['Brand'],
                'Product Name': product_name,
                'Product Code': product_code,
                'PDF Link': pdf_url or 'N/A'
            }
            self.all_products.append(product_data)
            logger.info(f"[OK] Product data saved: {product_name} {product_code}")
        except Exception as e:
            logger.error(f"Error scraping product {product_url}: {str(e)}", exc_info=True)

    def parse_product_name(self, h1_text):
        h1_text = h1_text.strip()
        parts = h1_text.split()

        if len(parts) >= 2:
            potential_code = parts[-1]
            if potential_code.isdigit() or (len(potential_code) <= 6 and any(c.isdigit() for c in potential_code)):
                product_code = potential_code
                product_name = ' '.join(parts[:-1])
            else:
                product_name = h1_text
                product_code = ''
        else:
            product_name = h1_text
            product_code = ''

        no_code_names = ['DUAL MATT', 'VELOX', 'VERSIS', 'MEGAX', 'REPOX', 'PRIMERPLAST', 'BUMPER COLOR', 'MULTY SEAL']
        if product_name.upper() in [n.upper() for n in no_code_names]:
            product_code = ''

        return product_name, product_code

    async def find_pdf_link(self, page):
        try:
            logger.info("Searching for Documentation section")
            await asyncio.sleep(2)
            links = await page.query_selector_all('a[href*=".pdf"]')
            logger.info(f"Found {len(links)} PDF links")

            for link in links:
                text = await link.text_content()
                href = await link.get_attribute('href')
                if text:
                    text = text.strip()
                    logger.info(f"Checking PDF link: {text}")
                if text and 'TDS' in text.upper() and 'EN' in text.upper():
                    logger.info(f"[OK] Found TDS EN link: {text}")
                    if href.startswith('/'):
                        return f"https://www.roberlo.com{href}"
                    return href

            for link in links:
                href = await link.get_attribute('href')
                if href and 'tds' in href.lower() and 'en' in href.lower():
                    logger.info(f"Found TDS link in href: {href}")
                    if href.startswith('/'):
                        return f"https://www.roberlo.com{href}"
                    return href

            logger.warning("TDS PDF link not found")
            return None
        except Exception as e:
            logger.error(f"Error finding PDF link: {str(e)}")
            return None

    async def save_to_csv(self, filename='Roberlo_UK.csv'):
        logger.info(f"Saving {len(self.all_products)} products to {filename}")
        try:
            if not self.all_products:
                logger.warning("No products to save")
                return
            fieldnames = ['Region', 'Country', 'Category', 'Company', 'Brand',
                          'Product Name', 'Product Code', 'PDF Link']
            with open(filename, 'w', newline='', encoding='utf-8') as csvfile:
                writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
                writer.writeheader()
                writer.writerows(self.all_products)
            logger.info(f"[OK] Successfully saved data to {filename}")
            logger.info(f"[OK] Total products saved: {len(self.all_products)}")
        except PermissionError:
            new_filename = f'Roberlo_UK_{datetime.now().strftime("%Y%m%d_%H%M%S")}.csv'
            logger.warning(f"Permission denied for {filename}. Saving to {new_filename} instead.")
            with open(new_filename, 'w', newline='', encoding='utf-8') as csvfile:
                writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
                writer.writeheader()
                writer.writerows(self.all_products)
            logger.info(f"[OK] Successfully saved data to {new_filename}")
        except Exception as e:
            logger.error(f"Error saving to CSV: {str(e)}", exc_info=True)

    async def run(self):
        logger.info("=" * 80)
        logger.info("Starting Roberlo Product Scraper")
        logger.info("=" * 80)

        async with async_playwright() as p:
            logger.info("Launching browser with stealth settings")
            browser = await p.chromium.launch(headless=True)
            context = await browser.new_context(
                viewport={'width': 1920, 'height': 1080},
                user_agent='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
                locale='en-GB',
                timezone_id='Europe/London'
            )
            await context.add_init_script("""
                Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
                window.chrome = {runtime: {}};
                Object.defineProperty(navigator, 'plugins', {get: () => [1,2,3,4,5]});
                Object.defineProperty(navigator, 'languages', {get: () => ['en-GB', 'en']});
            """)
            page = await context.new_page()

            try:
                for idx, (category_name, category_url) in enumerate(self.categories.items(), 1):
                    logger.info(f"\n{'=' * 80}")
                    logger.info(f"Category {idx}/{len(self.categories)}: {category_name}")
                    logger.info(f"{'=' * 80}\n")
                    await self.scrape_category(page, category_name, category_url)
                    if idx < len(self.categories):
                        await self.random_delay(6, 9)

                await self.save_to_csv()

                logger.info("\n" + "=" * 80)
                logger.info(f"[SUCCESS] Scraping completed successfully!")
                logger.info(f"[SUCCESS] Total products scraped: {len(self.all_products)}")
                logger.info("=" * 80 + "\n")
            except Exception as e:
                logger.error(f"Fatal error during scraping: {str(e)}", exc_info=True)
            finally:
                logger.info("Closing browser")
                await asyncio.sleep(3)  # Small delay before close to avoid connection issues
                await browser.close()

async def main():
    scraper = RoberloScraper()
    await scraper.run()

if __name__ == "__main__":
    asyncio.run(main())