import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from posting_policy import model_posting

class PdfModelContextTests(unittest.TestCase):
    def test_only_appended_link_lists_are_removed_without_mutating_source(self):
        original = 'Pay $200 before interview.\nhttps://visible.example/terms\nEmbedded PDF links (page destinations; labels may be unavailable):\nhttps://linkedin.com/?tracking=long\n\nSecond page: never share passwords.'
        job = {'raw_posting_text': original, 'company_website': 'https://company.example', 'source_file': 'F_example.pdf'}
        result = model_posting(job)
        self.assertEqual(job['raw_posting_text'], original)
        self.assertIn('Pay $200 before interview.', result['raw_posting_text'])
        self.assertIn('https://visible.example/terms', result['raw_posting_text'])
        self.assertIn('Second page: never share passwords.', result['raw_posting_text'])
        self.assertNotIn('tracking=long', result['raw_posting_text'])
        self.assertEqual(result['company_website'], 'https://company.example')
        self.assertNotIn('source_file', result)
