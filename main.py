#!/usr/bin/env python3
"""Main execution script for FreeJobAlert scraper.

Features:
- Smart processing: PDF-first extraction with HTML fallback
- Always generates SEO blog using Gemma 3
- Google Drive upload for FreeJobAlert PDFs (handled by SmartJobProcessor)
- External PDFs kept as URLs
"""

import sys
import logging
import argparse
from typing import List

from config import Config
from scraper import FreeJobAlertScraper
from supabase_client import SupabaseClient
from gdrive_uploader import GoogleDriveUploader
from indexing_notifier import notify_new_job

# Configure logging with UTF-8 encoding for Windows
logging.basicConfig(
    level=getattr(logging, Config.LOG_LEVEL),
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler(Config.LOG_FILE, encoding='utf-8'),
        logging.StreamHandler(sys.stdout)
    ]
)

logger = logging.getLogger(__name__)

def process_job(
    job: dict,
    scraper: FreeJobAlertScraper,
    supabase_client: SupabaseClient,
    gdrive_uploader: GoogleDriveUploader = None
) -> bool:
    """
    Process a single job with smart extraction and blog generation.
    
    Workflow:
    1. Extract data (PDF-first, HTML fallback) — handled by SmartJobProcessor
    2. Generate SEO blog (always) — handled by SmartJobProcessor
    3. Upload FreeJobAlert PDFs to Google Drive — handled by SmartJobProcessor
    4. Save to database
    
    Note: PDF upload is handled entirely by SmartJobProcessor (inside scraper).
          This function only needs to pass the processed data to Supabase.
    """
    try:
        # Fetch and process job details with smart processor
        logger.info(f"Processing: {job['title']}")
        
        # Smart processor handles the full pipeline:
        # 1. Extract HTML links (apply_url, pdf_url, official_website)
        # 2. Download PDF text or use HTML text
        # 3. LLM field extraction
        # 4. Upload FreeJobAlert PDFs to Google Drive
        # 5. Generate SEO blog
        details = scraper.get_job_details(job['details_url'], job)
        
        if not details:
            logger.warning(f"Could not fetch details for: {job['title']}")
            return False
        
        # Insert into Supabase
        inserted = supabase_client.insert_job(details)
        if inserted:
            logger.info(f"Successfully saved: {job['title']}")
            if details.get('pdf_url'):
                pdf_source = "Google Drive" if 'drive.google.com' in details['pdf_url'] else "External"
                logger.info(f"  -> PDF ({pdf_source}): {details['pdf_url'][:60]}...")
            if details.get('blog_article'):
                logger.info(f"  -> Blog: {len(details['blog_article'])} characters")

            slug_or_id = inserted.get('slug') or inserted.get('id')
            if slug_or_id:
                google_ok = notify_new_job(slug_or_id)
                if google_ok and inserted.get('id'):
                    try:
                        from datetime import datetime, timezone
                        supabase_client.client.table('jobs').update({
                            'google_indexed_at': datetime.now(timezone.utc).isoformat()
                        }).eq('id', inserted['id']).execute()
                    except Exception:
                        pass
            return True
        
        return False
        
    except Exception as e:
        logger.error(f"Error processing job {job.get('title')}: {e}")
        import traceback
        logger.debug(traceback.format_exc())
        return False

def main():
    """Main execution function."""
    parser = argparse.ArgumentParser(description='Scrape jobs from FreeJobAlert.com')
    parser.add_argument(
        '--category',
        type=str,
        help='Specific category to scrape (e.g., latest-notifications)'
    )
    parser.add_argument(
        '--max-pages',
        type=int,
        default=Config.MAX_PAGES_PER_CATEGORY,
        help=f'Maximum pages to scrape per category (default: {Config.MAX_PAGES_PER_CATEGORY})'
    )
    parser.add_argument(
        '--no-pdf',
        action='store_true',
        help='Skip PDF download and Google Drive upload'
    )
    
    args = parser.parse_args()
    
    try:
        # Validate configuration
        Config.validate()
        logger.info("Configuration validated successfully")
        
        # Initialize components
        logger.info("Initializing scraper components...")
        scraper = FreeJobAlertScraper()
        supabase_client = SupabaseClient()
        
        # Initialize Google Drive uploader if not disabled
        gdrive_uploader = None
        if not args.no_pdf:
            try:
                gdrive_uploader = GoogleDriveUploader()
                logger.info("[OK] Google Drive uploader initialized")
            except Exception as e:
                logger.warning(f"Google Drive uploader not available: {e}")
                logger.warning("PDFs will not be uploaded to Drive (URLs will still be saved)")
        
        # Determine categories to scrape
        if args.category:
            categories = [args.category]
        else:
            categories = Config.CATEGORIES
        
        logger.info(f"Starting scrape for categories: {categories}")
        logger.info("  - PDF-first extraction (Gemma 3 multimodal)")
        logger.info("  - HTML fallback (CSS parser)")
        logger.info("  - Always generates SEO blog")
        
        # Scrape jobs from all categories
        all_jobs = []
        for category in categories:
            try:
                jobs = scraper.scrape_category(category, args.max_pages)
                all_jobs.extend(jobs)
            except Exception as e:
                logger.error(f"Error scraping category {category}: {e}")
                continue
        
        logger.info(f"Total jobs scraped: {len(all_jobs)}")
        
        if not all_jobs:
            logger.warning("No jobs found")
            return
        
        logger.info(f"Found {len(all_jobs)} jobs. Processing with smart processor...")
        
        # Process each job
        processed = 0
        skipped = 0
        
        for job in all_jobs:
            try:
                # Check if already exists
                if supabase_client.job_exists(job['details_url']):
                    logger.info(f"Job already exists: {job['title']}")
                    skipped += 1
                    continue
                
                # Process the job
                if process_job(job, scraper, supabase_client, gdrive_uploader):
                    processed += 1
                    
            except Exception as e:
                logger.error(f"Error processing job: {e}")
                continue
        
        logger.info(f"\n{'='*60}")
        logger.info(f"Scraping complete!")
        logger.info(f"Total jobs found: {len(all_jobs)}")
        logger.info(f"Jobs processed: {processed}")
        logger.info(f"Jobs skipped (already exist): {skipped}")
        logger.info(f"{'='*60}\n")
        
    except KeyboardInterrupt:
        logger.info("\nScraping interrupted by user")
        sys.exit(0)
    except Exception as e:
        logger.error(f"Fatal error: {e}", exc_info=True)
        sys.exit(1)

if __name__ == '__main__':
    main()
