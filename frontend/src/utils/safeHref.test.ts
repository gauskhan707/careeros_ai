import { describe, expect, it } from 'vitest';
import { safeHref } from './safeHref';

describe('safeHref', () => {
  it('permits http and https URLs and normalizes whitespace', () => {
    expect(safeHref(' https://jobs.example.com/apply?id=42 ')).toBe(
      'https://jobs.example.com/apply?id=42',
    );
    expect(safeHref('http://127.0.0.1:8000/health')).toBe('http://127.0.0.1:8000/health');
  });

  it('blocks javascript, data, vbscript, and malformed URLs', () => {
    expect(safeHref('javascript:alert(1)')).toBeUndefined();
    expect(safeHref('  JAVASCRIPT:alert(document.cookie)  ')).toBeUndefined();
    expect(safeHref('data:text/html,<script>alert(1)</script>')).toBeUndefined();
    expect(safeHref('vbscript:msgbox(1)')).toBeUndefined();
    expect(safeHref('/relative-only')).toBeUndefined();
    expect(safeHref('')).toBeUndefined();
    expect(safeHref(null)).toBeUndefined();
  });
});
