# Zanzavat Bahuudeshiya Shaikshanik Sanstha — Website

A registered non-governmental organization dedicated to child welfare, health services, and rural development in Nagpur, Maharashtra, India.

**Live locally:** `python server.py` → http://127.0.0.1:5000

---

## Pages

| Page | File | Description |
|------|------|-------------|
| Home | `index.html` | Hero carousel, impact counters, programs preview, Instagram feed, AI chat |
| About Us | `about.html` | History, mission/vision, leadership team, timeline |
| Our Impact | `impact.html` | Statistics, beneficiary stories, achievement cards |
| Events | `events.html` + `events/*.html` | Static event listing cards linking to individual event detail pages (with legacy hash redirects) |
| Join Us | `join.html` | Volunteer registration form |
| Donate | `donate.html` | Online donation info and UPI QR section |
| Donate Goods | `donate-goods.html` | In-kind goods donation query form (clothes, books, rations, supplies) |
| Contact | `contact.html` | Contact form and office location |

## Project Structure

```
├── index.html          # Home page
├── about.html          # About us
├── impact.html         # Impact & stories
├── events.html         # Events listing (links to events/*.html)
├── events/             # Individual static event detail pages & template
├── join.html           # Volunteer registration
├── donate.html         # Online donation page
├── donate-goods.html   # In-kind goods donation page
├── contact.html        # Contact form
├── server.py           # Flask backend (API + protected static serving)
├── api/index.py        # Vercel serverless entrypoint
├── data/               # Private local JSON/CSV fallback storage (gitignored, outside public/)
├── requirements.txt    # Python dependencies
├── .env                # Environment variables (Supabase, Mail, Groq)
└── public/
    ├── robots.txt, sitemap.xml, llms.txt, llms-full.txt
    └── assets/
        ├── css/
        │   └── style.css       # Single stylesheet (responsive)
        ├── js/
        │   ├── main.js         # Core app (nav, scroll, carousel, lazy videos, forms, AI chat)
        │   ├── gallery.js      # Lightbox system (used by events/*.html) & gallery controls
        │   └── events.js       # Legacy hash-based events router
        ├── data/
        │   └── events.json     # Public events reference JSON
        └── images/             # WebP images, logo PNG, and gallery videos/posters
```

## Tech Stack

- **Frontend:** Vanilla HTML5, CSS3 (custom properties, grid, flexbox), vanilla JavaScript (ES6 classes)
- **Backend:** Python 3 / Flask
- **Database:** Supabase (with local JSON/CSV fallback)
- **AI Chat:** Groq API (OpenAI-compatible)
- **Email:** Flask-Mail (Gmail SMTP)

## Backend API Endpoints

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/api/register` | POST | Volunteer registration (name, email, phone, interest, message) |
| `/api/contact` | POST | Contact form submission (name, email, phone, subject, message) |
| `/api/donate-goods` | POST | In-kind goods donation query (name, email, phone, category, items, delivery_method, address, message) |
| `/api/chat` | POST | AI chat assistant (message + optional history → Groq API → reply) |

## Setup

1. Install Python dependencies:
  ```bash
  pip install -r requirements.txt
  ```

2. Configure `.env` with your credentials:
  ```
  SUPABASE_URL=your_url
  SUPABASE_KEY=your_key
  MAIL_USERNAME=your_email
  MAIL_PASSWORD=your_app_password
  GROQ_API_KEY=your_groq_key
  ```

3. Run the server:
  ```bash
  python server.py
  ```

4. Open http://127.0.0.1:5000 in your browser.

## Features

- **Responsive Design** — Mobile-first layout with hamburger menu, works across all screen sizes
- **Hero Carousel** — Auto-rotating slides with touch swipe support
- **Scroll Reveal Animations** — Intersection Observer-based fade-in on scroll
- **Static Events & Lightbox** — Event cards in `events.html` link to dedicated SEO-ready pages in `events/*.html` (with legacy hash redirects), backed by the accessible lightbox in `gallery.js`
- **Lightbox** — Click-to-expand images with keyboard and swipe navigation
- **AI Chat Assistant** — Floating chat widget powered by Groq API
- **Form Handling** — Client-side validation with server-side persistence (Supabase + local fallback)
- **Counter Animations** — Animated statistics with easing on viewport entry
- **Accessibility** — ARIA labels, semantic HTML, keyboard navigation support

## Image Guidelines

See `public/assets/images/README.md` for sizing and naming conventions for all image assets.

---

Nagpur, Maharashtra, India · [Instagram @zanzavat_sanstha](https://www.instagram.com/zanzavat_sanstha)
