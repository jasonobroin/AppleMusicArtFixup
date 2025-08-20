#!/usr/bin/env python3
"""
Enhanced Cover Art Finder Web Interface
Reads CSV of missing artwork albums and displays potential cover art options from multiple sources
with smart fuzzy matching and comprehensive search strategies
"""

import os
import sys
import csv
import json
import requests
import tempfile
import io
import subprocess
import re
import urllib.parse
import time
from PIL import Image
from flask import Flask, render_template, request, redirect, url_for, flash, send_file, jsonify
from markupsafe import Markup
import pandas as pd
from urllib.parse import quote, quote_plus

# Configuration
CSV_FILE = 'albums_without_cover_art.csv'
SEARCH_LIMIT = 8  # Number of results to fetch per album
STATIC_FOLDER = 'static'
CACHE_FOLDER = f'{STATIC_FOLDER}/cache'
APPLIED_ARTWORK_FILE = f"{CACHE_FOLDER}/applied_artwork.json"

# Initialize Flask app
app = Flask(__name__)
app.secret_key = 'music_artwork_finder_secret_key'

# Ensure cache directory exists
os.makedirs(CACHE_FOLDER, exist_ok=True)

# Initialize applied artwork tracking
if not os.path.exists(APPLIED_ARTWORK_FILE):
    with open(APPLIED_ARTWORK_FILE, 'w') as f:
        json.dump({}, f)


class SmartArtworkSearcher:
    """Enhanced artwork searcher with multiple sources and fuzzy matching"""

    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
        })

    def normalize_text(self, text):
        """Normalize text for better matching"""
        if not text:
            return ""

        # Convert to lowercase
        text = text.lower()

        # Remove common words that might interfere with matching
        text = re.sub(r'\b(the|a|an)\b', '', text)

        # Handle common variations
        text = text.replace('&', 'and')
        text = re.sub(r'\bfeat\.?\b', 'featuring', text)
        text = re.sub(r'\bft\.?\b', 'featuring', text)

        # Remove special characters and extra spaces
        text = re.sub(r'[^\w\s]', ' ', text)
        text = re.sub(r'\s+', ' ', text).strip()
        return text

    def fuzzy_match(self, text1, text2, threshold=0.6):
        """Improved fuzzy matching based on word overlap and similarity"""
        if not text1 or not text2:
            return False

        norm1 = self.normalize_text(text1)
        norm2 = self.normalize_text(text2)

        # Exact match after normalization
        if norm1 == norm2:
            return True

        words1 = set(norm1.split())
        words2 = set(norm2.split())

        if not words1 or not words2:
            return False

        # Calculate Jaccard similarity
        intersection = words1.intersection(words2)
        union = words1.union(words2)

        jaccard = len(intersection) / len(union) if union else 0

        # Also check if one is a substring of the other (for cases like "Greatest Hits" vs "The Greatest Hits")
        substring_match = (norm1 in norm2) or (norm2 in norm1)

        return jaccard >= threshold or substring_match

    def search_itunes_artwork(self, artist, album):
        """Enhanced iTunes search with multiple query strategies"""
        results = []

        try:
            # Strategy 1: Exact search
            query = f"{artist} {album}".strip()
            results.extend(self._itunes_query(query, artist, album, "iTunes Exact"))

            # Strategy 2: Artist-focused search if we didn't get good results
            if len(results) < 3:
                query = f'"{artist}"'
                results.extend(self._itunes_query(query, artist, album, "iTunes Artist"))

            # Strategy 3: Album-focused search
            if len(results) < 5:
                query = f'"{album}"'
                results.extend(self._itunes_query(query, artist, album, "iTunes Album"))

        except Exception as e:
            print(f"  iTunes search error: {e}")

        return results

    def _itunes_query(self, query, target_artist, target_album, source_label):
        """Execute a single iTunes query"""
        try:
            url = "https://itunes.apple.com/search"
            params = {
                'term': query,
                'entity': 'album',
                'limit': 15,
                'media': 'music'
            }

            response = self.session.get(url, params=params, timeout=15)
            if response.status_code != 200:
                return []

            data = response.json()
            results = []

            # Score and filter results
            for item in data.get('results', []):
                result_artist = item.get('artistName', '')
                result_album = item.get('collectionName', '')

                # Calculate match scores
                artist_match = self.fuzzy_match(target_artist, result_artist)
                album_match = self.fuzzy_match(target_album, result_album)

                # Accept if both match, or if one matches strongly and the other partially
                if (artist_match and album_match) or \
                   (artist_match and self.fuzzy_match(target_album, result_album, 0.4)) or \
                   (album_match and self.fuzzy_match(target_artist, result_artist, 0.4)):

                    artwork_url = item.get('artworkUrl100', '')
                    if artwork_url:
                        # Get high-res version
                        artwork_url = artwork_url.replace('100x100bb', '600x600bb')

                        results.append({
                            'artist': result_artist,
                            'album': result_album,
                            'artwork_url': artwork_url,
                            'release_date': item.get('releaseDate', ''),
                            'genre': item.get('primaryGenreName', ''),
                            'source': source_label,
                            'match_quality': 'High' if (artist_match and album_match) else 'Medium'
                        })

            return results[:3]  # Limit per strategy

        except Exception as e:
            print(f"  iTunes query error: {e}")
            return []

    def search_musicbrainz_artwork(self, artist, album):
        """Search MusicBrainz + Cover Art Archive"""
        results = []

        try:
            # Strategy 1: Exact search
            query = f'artist:"{artist}" AND release:"{album}"'
            results.extend(self._musicbrainz_query(query, artist, album, "MusicBrainz Exact"))

            # Strategy 2: Looser search if no results
            if not results:
                query = f'artist:{artist} AND release:{album}'
                results.extend(self._musicbrainz_query(query, artist, album, "MusicBrainz Fuzzy"))

            # Strategy 3: Artist-only search for popular albums
            if len(results) < 2:
                query = f'artist:"{artist}"'
                results.extend(self._musicbrainz_query(query, artist, album, "MusicBrainz Artist", limit=20))

        except Exception as e:
            print(f"  MusicBrainz search error: {e}")

        return results

    def _musicbrainz_query(self, query, target_artist, target_album, source_label, limit=10):
        """Execute a single MusicBrainz query"""
        try:
            mb_url = "https://musicbrainz.org/ws/2/release/"
            params = {
                'query': query,
                'fmt': 'json',
                'limit': limit
            }

            response = self.session.get(mb_url, params=params, timeout=15)
            if response.status_code != 200:
                return []

            data = response.json()
            results = []

            for release in data.get('releases', []):
                # Extract release info
                release_title = release.get('title', '')
                artist_credits = release.get('artist-credit', [])
                release_artist = artist_credits[0].get('name', '') if artist_credits else ''

                # Check if this matches our target
                artist_match = self.fuzzy_match(target_artist, release_artist)
                album_match = self.fuzzy_match(target_album, release_title)

                if artist_match and album_match:
                    mb_id = release.get('id')
                    if mb_id:
                        # Try to get cover art from Cover Art Archive
                        artwork_url = self._get_cover_art_archive_image(mb_id)
                        if artwork_url:
                            results.append({
                                'artist': release_artist,
                                'album': release_title,
                                'artwork_url': artwork_url,
                                'release_date': release.get('date', ''),
                                'genre': 'Various',  # MusicBrainz doesn't provide simple genre
                                'source': source_label,
                                'match_quality': 'High' if (artist_match and album_match) else 'Medium'
                            })

            return results[:2]  # Limit results

        except Exception as e:
            print(f"  MusicBrainz query error: {e}")
            return []

    def _get_cover_art_archive_image(self, mbid):
        """Get cover art from Cover Art Archive"""
        try:
            cover_url = f"https://coverartarchive.org/release/{mbid}/front"

            # First check if cover art exists
            response = self.session.head(cover_url, timeout=10)
            if response.status_code == 200:
                return cover_url

            # Try getting the release info to find other images
            info_url = f"https://coverartarchive.org/release/{mbid}"
            response = self.session.get(info_url, timeout=10)

            if response.status_code == 200:
                data = response.json()
                images = data.get('images', [])

                # Look for front cover first, then any image
                for img in images:
                    if 'Front' in img.get('types', []):
                        return img.get('image', '')

                # If no front cover, use first available
                if images:
                    return images[0].get('image', '')

        except Exception as e:
            print(f"  Cover Art Archive error: {e}")

        return None

    def search_lastfm_artwork(self, artist, album):
        """Search Last.fm for artwork (requires API key)"""
        results = []

        # Add your Last.fm API key here for better results
        api_key = "YOUR_LASTFM_API_KEY"  # Get free at https://www.last.fm/api/account/create

        if api_key == "YOUR_LASTFM_API_KEY":
            return results  # Skip if no API key

        try:
            url = "http://ws.audioscrobbler.com/2.0/"
            params = {
                'method': 'album.getinfo',
                'api_key': api_key,
                'artist': artist,
                'album': album,
                'format': 'json'
            }

            response = self.session.get(url, params=params, timeout=10)
            if response.status_code == 200:
                data = response.json()
                album_info = data.get('album', {})
                images = album_info.get('image', [])

                # Get the largest image
                for img in reversed(images):
                    if img.get('size') in ['extralarge', 'large', 'medium']:
                        img_url = img.get('#text')
                        if img_url and img_url.strip() and not img_url.endswith('2a96cbd8b46e442fc41c2b86b821562f.png'):
                            results.append({
                                'artist': artist,
                                'album': album,
                                'artwork_url': img_url,
                                'release_date': '',
                                'genre': '',
                                'source': 'Last.fm',
                                'match_quality': 'High'
                            })
                            break

        except Exception as e:
            print(f"  Last.fm search error: {e}")

        return results

    def search_deezer_artwork(self, artist, album):
        """Search Deezer for artwork (no API key required)"""
        results = []

        try:
            # Search Deezer
            query = f"{artist} {album}".strip()
            url = "https://api.deezer.com/search/album"
            params = {
                'q': query,
                'limit': 10
            }

            response = self.session.get(url, params=params, timeout=10)
            if response.status_code == 200:
                data = response.json()

                for item in data.get('data', []):
                    result_artist = item.get('artist', {}).get('name', '')
                    result_album = item.get('title', '')

                    # Check match quality
                    if (self.fuzzy_match(artist, result_artist) and
                        self.fuzzy_match(album, result_album)):

                        # Get different size options
                        artwork_url = item.get('cover_xl') or item.get('cover_big') or item.get('cover_medium')

                        if artwork_url:
                            results.append({
                                'artist': result_artist,
                                'album': result_album,
                                'artwork_url': artwork_url,
                                'release_date': item.get('release_date', ''),
                                'genre': item.get('genre_id', ''),
                                'source': 'Deezer',
                                'match_quality': 'High'
                            })
                            break  # Only take the best match

        except Exception as e:
            print(f"  Deezer search error: {e}")

        return results

    def search_all_sources(self, artist, album):
        """Search all available sources and combine results"""
        print(f"  Searching: {artist} - {album}")
        all_results = []

        # Search each source with small delays
        sources = [
            ("iTunes", self.search_itunes_artwork),
            ("MusicBrainz", self.search_musicbrainz_artwork),
            ("Last.fm", self.search_lastfm_artwork),
            ("Deezer", self.search_deezer_artwork)
        ]

        for source_name, search_func in sources:
            try:
                print(f"    Trying {source_name}...")
                results = search_func(artist, album)
                if results:
                    print(f"    ✓ Found {len(results)} results from {source_name}")
                    all_results.extend(results)
                else:
                    print(f"    ✗ No results from {source_name}")

                time.sleep(0.3)  # Be nice to APIs
            except Exception as e:
                print(f"    Error with {source_name}: {e}")

        # Remove duplicates and sort by quality
        seen_urls = set()
        unique_results = []

        for result in all_results:
            url = result['artwork_url']
            if url not in seen_urls:
                seen_urls.add(url)
                unique_results.append(result)

        # Sort by match quality (High first) and source preference
        source_priority = {'iTunes': 1, 'MusicBrainz': 2, 'Deezer': 3, 'Last.fm': 4}

        unique_results.sort(key=lambda x: (
            0 if x['match_quality'] == 'High' else 1,
            source_priority.get(x['source'].split()[0], 5)
        ))

        return unique_results[:SEARCH_LIMIT]


def search_cover_art(artist, album):
    """
    Enhanced cover art search using multiple sources and smart matching

    Args:
        artist (str): Artist name
        album (str): Album name

    Returns:
        list: List of potential artwork URLs and metadata
    """
    searcher = SmartArtworkSearcher()
    return searcher.search_all_sources(artist, album)


def load_albums_from_csv():
    """
    Load the list of albums without cover art from CSV

    Returns:
        list: List of album dictionaries
    """
    try:
        if not os.path.exists(CSV_FILE):
            print(f"Error: CSV file '{CSV_FILE}' not found")
            return []

        df = pd.read_csv(CSV_FILE)
        return df.to_dict('records')
    except Exception as e:
        print(f"Error loading CSV: {e}")
        return []


def find_all_cover_art():
    """
    Enhanced function to find cover art for all albums using multiple sources and smart matching

    Returns:
        dict: Dictionary mapping album keys to potential cover art
    """
    cache_file = f"{CACHE_FOLDER}/artwork_cache.json"

    # Check if cache exists and is recent (less than 24 hours old)
    if os.path.exists(cache_file):
        cache_age = time.time() - os.path.getmtime(cache_file)
        if cache_age < 86400:  # 24 hours in seconds
            print("Loading cached artwork results...")
            with open(cache_file, 'r') as f:
                return json.load(f)
        else:
            print("Cache is old, refreshing artwork search...")

    albums = load_albums_from_csv()
    if not albums:
        return {}

    artwork_results = {}
    total_albums = len(albums)

    print(f"Searching for artwork for {total_albums} albums using enhanced search...")
    print("This may take a few minutes with multiple sources...\n")

    for i, album_info in enumerate(albums):
        album_name = album_info['Album']
        artist_name = album_info['Artist']

        print(f"[{i+1}/{total_albums}] Processing: {artist_name} - {album_name}")

        album_key = f"{album_name} - {artist_name}"

        # Use enhanced search
        results = search_cover_art(artist_name, album_name)

        if results:
            print(f"  ✓ Found {len(results)} artwork options")
        else:
            print(f"  ✗ No artwork found")

        artwork_results[album_key] = {
            'album': album_name,
            'artist': artist_name,
            'results': results
        }

        # Small delay between albums
        time.sleep(0.5)

    # Save results to cache
    print(f"\nCaching results for future use...")
    with open(cache_file, 'w') as f:
        json.dump(artwork_results, f, indent=2)

    success_count = sum(1 for result in artwork_results.values() if result['results'])
    print(f"\n{'='*50}")
    print(f"SEARCH COMPLETE")
    print(f"{'='*50}")
    print(f"Total albums: {total_albums}")
    print(f"Found artwork for: {success_count} albums ({success_count/total_albums*100:.1f}%)")
    print(f"No artwork found: {total_albums - success_count} albums")
    print(f"{'='*50}\n")

    return artwork_results


def get_applied_artwork():
    """Get the list of albums that have already had artwork applied"""
    if os.path.exists(APPLIED_ARTWORK_FILE):
        with open(APPLIED_ARTWORK_FILE, 'r') as f:
            return json.load(f)
    return {}


def mark_artwork_applied(album_key, artwork_url):
    """Mark an album as having had artwork applied"""
    applied = get_applied_artwork()
    applied[album_key] = {
        'url': artwork_url,
        'timestamp': pd.Timestamp.now().isoformat()
    }
    with open(APPLIED_ARTWORK_FILE, 'w') as f:
        json.dump(applied, f)


def apply_artwork(album_name, artist_name, artwork_url, force_reapply=False):
    """Apply artwork to an album in the Music/iTunes library using multiple fallback approaches."""
    try:
        # Download the image
        response = requests.get(artwork_url)
        if response.status_code != 200:
            print(f"Failed to download image from {artwork_url}")
            return False

        # Save the image to Desktop with a unique name
        import time
        timestamp = str(int(time.time()))
        desktop_path = os.path.expanduser(f"~/Desktop/temp_artwork_{timestamp}.jpg")

        # Ensure we have a proper JPEG image
        with Image.open(io.BytesIO(response.content)) as img:
            # Convert to RGB if necessary (removes alpha channel)
            if img.mode in ('RGBA', 'LA', 'P'):
                img = img.convert('RGB')
            # Save as high-quality JPEG
            img.save(desktop_path, 'JPEG', quality=95)

        # Make sure the file has the right permissions
        os.chmod(desktop_path, 0o644)

        # Escape special characters for AppleScript
        safe_album = album_name.replace('"', '\\"').replace('\\', '\\\\').replace('\n', ' ').replace('\r', ' ')
        safe_artist = artist_name.replace('"', '\\"').replace('\\', '\\\\').replace('\n', ' ').replace('\r', ' ')

        # Try applying artwork using AppleScript
        applescript = f'''
        tell application "Music"
            set foundTracks to (every track whose album is "{safe_album}" and artist is "{safe_artist}")

            if (count of foundTracks) > 0 then
                set theTrack to item 1 of foundTracks

                try
                    -- Clear existing artwork first
                    set artworks of theTrack to {{}}

                    -- Read the image file
                    set imageFile to POSIX file "{desktop_path}"
                    set imageData to (read imageFile as «class PNGf»)

                    -- Set the artwork data directly
                    set data of (make new artwork at theTrack) to imageData
                    return "success"
                on error errMsg
                    return "error: " & errMsg
                end try
            else
                return "no_tracks_found"
            end if
        end tell
        '''

        result = subprocess.run(['osascript', '-e', applescript],
                                capture_output=True, text=True, timeout=30)

        if result.returncode == 0 and result.stdout.strip() == "success":
            print(f"Successfully applied artwork to '{album_name}' by '{artist_name}'")
            os.remove(desktop_path)
            return True

    except Exception as e:
        print(f"Error applying artwork: {e}")
        # Clean up files if they exist
        if 'desktop_path' in locals() and os.path.exists(desktop_path):
            try:
                os.remove(desktop_path)
            except:
                pass

    return False


@app.route('/')
def index():
    """Homepage route - displays all albums with missing artwork and found options"""
    artwork_results = find_all_cover_art()
    applied_artwork = get_applied_artwork()

    return render_template('index.html',
                          artwork_results=artwork_results,
                          applied_artwork=applied_artwork)

@app.route('/album/<path:album_key>')
def album_detail(album_key):
    """Album detail page - shows all artwork options for a specific album"""
    artwork_results = find_all_cover_art()
    album_info = artwork_results.get(album_key)
    applied_artwork = get_applied_artwork()

    if not album_info:
        return redirect(url_for('index'))

    return render_template('album_detail.html',
                          album_key=album_key,
                          album_info=album_info,
                          applied=album_key in applied_artwork)

@app.route('/apply/<path:album_key>', methods=['POST'])
def apply_artwork_route(album_key):
    """Apply selected artwork to an album"""
    artwork_url = request.form.get('artwork_url')

    if not artwork_url:
        flash('No artwork URL provided', 'error')
        return redirect(url_for('album_detail', album_key=album_key))

    artwork_results = find_all_cover_art()
    album_info = artwork_results.get(album_key)

    if not album_info:
        flash('Album not found', 'error')
        return redirect(url_for('index'))

    # Apply the artwork
    success = apply_artwork(album_info['album'], album_info['artist'], artwork_url)

    if success:
        # Mark as applied
        mark_artwork_applied(album_key, artwork_url)
        flash(f'Successfully applied artwork to "{album_info["album"]}" by "{album_info["artist"]}"', 'success')
    else:
        flash(f'Failed to apply artwork to "{album_info["album"]}" by "{album_info["artist"]}"', 'error')

    return redirect(url_for('album_detail', album_key=album_key))

@app.route('/clear_artwork_status/<path:album_key>', methods=['POST'])
def clear_artwork_status(album_key):
    """Clear the 'artwork applied' status for an album"""
    try:
        applied_artwork = get_applied_artwork()

        if album_key in applied_artwork:
            del applied_artwork[album_key]
            with open(APPLIED_ARTWORK_FILE, 'w') as f:
                json.dump(applied_artwork, f)
            flash(f'Artwork status cleared. You can now apply new artwork.', 'success')
        else:
            flash('This album is not marked as having artwork applied.', 'info')

        referrer = request.referrer
        if referrer and referrer.startswith(request.host_url):
            return redirect(referrer)
        else:
            return redirect(url_for('album_detail', album_key=album_key))

    except Exception as e:
        flash(f'Error clearing artwork status: {str(e)}', 'error')
        return redirect(url_for('album_detail', album_key=album_key))

@app.route('/download_artwork/<path:album_key>')
def download_artwork(album_key):
    """Download artwork file for manual application"""
    artwork_url = request.args.get('artwork_url')

    if not artwork_url:
        flash('No artwork URL provided', 'error')
        return redirect(url_for('album_detail', album_key=album_key))

    artwork_results = find_all_cover_art()
    album_info = artwork_results.get(album_key)

    if not album_info:
        flash('Album not found', 'error')
        return redirect(url_for('index'))

    try:
        response = requests.get(artwork_url)
        if response.status_code != 200:
            flash('Failed to download artwork', 'error')
            return redirect(url_for('album_detail', album_key=album_key))

        safe_album = re.sub(r'[^\w\s-]', '', album_info['album']).strip()
        safe_artist = re.sub(r'[^\w\s-]', '', album_info['artist']).strip()
        filename = f"{safe_artist} - {safe_album}.jpg"

        with Image.open(io.BytesIO(response.content)) as img:
            if img.mode in ('RGBA', 'LA', 'P'):
                img = img.convert('RGB')

            temp_file = tempfile.NamedTemporaryFile(delete=False, suffix='.jpg')
            img.save(temp_file.name, 'JPEG', quality=95)
            temp_file.close()

            return send_file(
                temp_file.name,
                as_attachment=True,
                download_name=filename,
                mimetype='image/jpeg'
            )

    except Exception as e:
        flash(f'Error downloading artwork: {str(e)}', 'error')
        return redirect(url_for('album_detail', album_key=album_key))

@app.route('/save_to_desktop/<path:album_key>', methods=['POST'])
def save_to_desktop(album_key):
    """Save artwork to Desktop for manual application"""
    artwork_url = request.form.get('artwork_url')

    if not artwork_url:
        flash('No artwork URL provided', 'error')
        return redirect(url_for('album_detail', album_key=album_key))

    artwork_results = find_all_cover_art()
    album_info = artwork_results.get(album_key)

    if not album_info:
        flash('Album not found', 'error')
        return redirect(url_for('index'))

    try:
        # Download the image
        response = requests.get(artwork_url)
        if response.status_code != 200:
            flash('Failed to download artwork', 'error')
            return redirect(url_for('album_detail', album_key=album_key))

        # Clean up filename for safe file naming
        safe_album = re.sub(r'[^\w\s-]', '', album_info['album']).strip()
        safe_artist = re.sub(r'[^\w\s-]', '', album_info['artist']).strip()
        filename = f"{safe_artist} - {safe_album} - Artwork.jpg"

        # Save to Desktop
        desktop_path = os.path.expanduser(f"./album_artwork/{filename}")

        with Image.open(io.BytesIO(response.content)) as img:
            # Convert to RGB if necessary
            if img.mode in ('RGBA', 'LA', 'P'):
                img = img.convert('RGB')

            # Save as high-quality JPEG
            img.save(desktop_path, 'JPEG', quality=95)

        # Create flash message with copyable path
        flash_message = Markup(f'''Artwork saved successfully!<br>
        <strong>File path:</strong> <span class="file-path" onclick="copyToClipboard(this)" title="Click to copy path">{desktop_path}</span><br>
        <small>💡 Click the path above to copy it, then use Cmd+Shift+G in Finder to navigate directly to the file</small>''')
        flash(flash_message, 'success')

        # Mark as manually downloaded for tracking
        mark_artwork_applied(album_key, artwork_url)

    except Exception as e:
        flash(f'Error saving artwork to Desktop: {str(e)}', 'error')

    return redirect(url_for('album_detail', album_key=album_key))


def main():
    """Main function to run the artwork finder web interface"""
    print("Cover Art Finder Web Interface")
    print("-----------------------------")
    
    # Check if CSV exists
    if not os.path.exists(CSV_FILE):
        print(f"Error: CSV file '{CSV_FILE}' not found.")
        print("Please run artwork_scanner.py first to generate the CSV.")
        sys.exit(1)

    # Ensure static folders exist
    os.makedirs(STATIC_FOLDER, exist_ok=True)
    
    print("Starting web server...")
    print("Open http://127.0.0.1:5000/ in your browser to view the results")
    app.run(debug=True)

if __name__ == "__main__":
    main()