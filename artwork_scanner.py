#!/usr/bin/env python3
#!/usr/bin/env python3
"""
Music Library Artwork Scanner with Local Image Fetch
Finds albums in your Music/iTunes library that are missing cover art
and downloads artwork to local files for manual addition
"""

import sys
import os
import pandas as pd
import requests
import json
import re
import time
from datetime import datetime
from urllib.parse import quote
from io import BytesIO

try:
    import appscript
except ImportError:
    print("Required package 'appscript' not found.")
    print("Please install it using: pip install appscript")
    sys.exit(1)

try:
    from PIL import Image
except ImportError:
    print("Required package 'Pillow' not found.")
    print("Please install it using: pip install Pillow")
    sys.exit(1)


class ArtworkFetcher:
    """Handles fetching artwork from various online sources"""

    def __init__(self, output_dir="album_artwork"):
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36'
        })
        self.output_dir = output_dir

        # Create output directory if it doesn't exist
        if not os.path.exists(output_dir):
            os.makedirs(output_dir)

    def normalize_text(self, text):
        """Normalize text for better matching"""
        if not text:
            return ""

        # Remove common words that might interfere with matching
        text = re.sub(r'\b(the|a|an)\b', '', text.lower())
        # Remove special characters and extra spaces
        text = re.sub(r'[^\w\s]', ' ', text)
        text = re.sub(r'\s+', ' ', text).strip()
        return text

    def fuzzy_match(self, text1, text2, threshold=0.6):
        """Simple fuzzy matching based on word overlap"""
        if not text1 or not text2:
            return False

        words1 = set(self.normalize_text(text1).split())
        words2 = set(self.normalize_text(text2).split())

        if not words1 or not words2:
            return False

        intersection = words1.intersection(words2)
        union = words1.union(words2)

        return len(intersection) / len(union) >= threshold

    def sanitize_filename(self, filename):
        """Sanitize filename for safe saving"""
        # Remove or replace invalid filename characters
        filename = re.sub(r'[<>:"/\\|?*]', '_', filename)
        filename = re.sub(r'\s+', ' ', filename).strip()
        return filename[:200]  # Limit length

    def search_itunes_artwork(self, artist, album):
        """Search for artwork using iTunes Search API"""
        try:
            # Clean up search terms
            artist_clean = artist.strip().replace('&', 'and')
            album_clean = album.strip().replace('&', 'and')

            # Try exact match first
            query = f"{artist_clean} {album_clean}".strip()
            url = f"https://itunes.apple.com/search?term={quote(query)}&media=music&entity=album&limit=15"

            response = self.session.get(url, timeout=15)
            if response.status_code == 200:
                data = response.json()

                # First try exact matches
                for result in data.get('results', []):
                    result_artist = result.get('artistName', '')
                    result_album = result.get('collectionName', '')

                    if (self.fuzzy_match(artist, result_artist) and
                        self.fuzzy_match(album, result_album)):

                        artwork_url = result.get('artworkUrl100', '')
                        if artwork_url:
                            # Get high-res version
                            artwork_url = artwork_url.replace('100x100bb', '600x600bb')
                            return self._download_and_save_image(artwork_url, artist, album, "iTunes")

                # Try looser matching if no exact match
                for result in data.get('results', []):
                    result_artist = result.get('artistName', '')
                    result_album = result.get('collectionName', '')

                    if (self.fuzzy_match(artist, result_artist, threshold=0.4) and
                        self.fuzzy_match(album, result_album, threshold=0.4)):

                        artwork_url = result.get('artworkUrl100', '')
                        if artwork_url:
                            artwork_url = artwork_url.replace('100x100bb', '600x600bb')
                            return self._download_and_save_image(artwork_url, artist, album, "iTunes")

        except Exception as e:
            print(f"  iTunes search error: {e}")

        return None

    def search_lastfm_artwork(self, artist, album):
        """Search for artwork using Last.fm API"""
        try:
            # Note: Add your Last.fm API key here for better results
            api_key = "YOUR_LASTFM_API_KEY"  # Get free key at https://www.last.fm/api/account/create

            if api_key == "YOUR_LASTFM_API_KEY":
                return None  # Skip if no API key provided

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
                    if img.get('size') in ['extralarge', 'large']:
                        img_url = img.get('#text')
                        if img_url and img_url != '':
                            return self._download_and_save_image(img_url, artist, album, "LastFM")

        except Exception as e:
            print(f"  Last.fm search error: {e}")

        return None

    def search_musicbrainz_artwork(self, artist, album):
        """Search for artwork using MusicBrainz + Cover Art Archive"""
        try:
            # Search MusicBrainz for release
            query = f'artist:"{artist}" AND release:"{album}"'
            mb_url = f"https://musicbrainz.org/ws/2/release/?query={quote(query)}&fmt=json&limit=5"

            response = self.session.get(mb_url, timeout=10)
            if response.status_code == 200:
                data = response.json()

                for release in data.get('releases', []):
                    mb_id = release.get('id')
                    if mb_id:
                        # Try to get cover art from Cover Art Archive
                        cover_url = f"https://coverartarchive.org/release/{mb_id}/front"

                        cover_response = self.session.get(cover_url, timeout=10)
                        if cover_response.status_code == 200:
                            return self._save_image_data(cover_response.content, artist, album, "MusicBrainz")

        except Exception as e:
            print(f"  MusicBrainz search error: {e}")

        return None

    def _download_and_save_image(self, url, artist, album, source):
        """Download image from URL and save locally"""
        try:
            response = self.session.get(url, timeout=15)
            if response.status_code == 200:
                return self._save_image_data(response.content, artist, album, source)
        except Exception as e:
            print(f"    Error downloading from {source}: {e}")
        return None

    def _save_image_data(self, image_data, artist, album, source):
        """Save image data to local file"""
        try:
            # Validate it's an image and convert to JPEG if needed
            img = Image.open(BytesIO(image_data))

            # Convert to RGB if necessary
            if img.mode != 'RGB':
                img = img.convert('RGB')

            # Resize if too large
            if img.width > 800 or img.height > 800:
                img = img.resize((600, 600), Image.Resampling.LANCZOS)

            # Create filename
            safe_artist = self.sanitize_filename(artist)
            safe_album = self.sanitize_filename(album)
            filename = f"{safe_artist} - {safe_album}.jpg"
            filepath = os.path.join(self.output_dir, filename)

            # Save image
            img.save(filepath, format='JPEG', quality=90)

            print(f"  ✓ Saved artwork from {source}: {filename}")
            return filepath

        except Exception as e:
            print(f"    Error saving image: {e}")

        return None

    def find_artwork(self, artist, album):
        """Try multiple sources to find artwork"""
        print(f"Searching for: {artist} - {album}")

        # Try different sources in order of preference
        sources = [
            self.search_itunes_artwork,
            self.search_lastfm_artwork,
            self.search_musicbrainz_artwork
        ]

        for source in sources:
            try:
                result = source(artist, album)
                if result:
                    return result
                time.sleep(0.5)  # Be nice to APIs
            except Exception as e:
                print(f"  Error with {source.__name__}: {e}")
                continue

        print(f"  ✗ No artwork found")
        return None


def has_cover_art(track):
    """
    Check if a track has cover artwork.

    Args:
        track: An appscript track object

    Returns:
        bool: True if artwork exists, False otherwise
    """
    try:
        # Check if the track has any artwork items
        artworks = track.artworks()
        return len(artworks) > 0
    except Exception as e:
        print(f"Error checking artwork for '{track.name()}': {e}")
        return False


def get_albums_without_artwork():
    """
    Scan the Music/iTunes library and find albums without cover art.

    Returns:
        dict: Dictionary of albums without artwork
    """
    try:
        # Connect to Music app
        music = appscript.app('Music')

        # Get all tracks in the library
        print("Connecting to Music library...")
        library_tracks = music.library_playlists[1].tracks()

        # Dictionary to track albums without artwork
        albums_without_artwork = {}

        total_tracks = len(library_tracks)
        print(f"Scanning {total_tracks} tracks for albums without cover art...")

        # Progress tracking
        last_percent = 0
        start_time = datetime.now()

        # Check each track
        for i, track in enumerate(library_tracks, 1):
            # Show progress every 5%
            current_percent = int((i / total_tracks) * 100)
            if current_percent % 5 == 0 and current_percent > last_percent:
                elapsed = datetime.now() - start_time
                print(f"Progress: {current_percent}% ({i}/{total_tracks} tracks, elapsed: {elapsed})")
                last_percent = current_percent

            try:
                # Skip tracks without album or artist info
                if not track.album() or not track.artist():
                    continue

                album_name = track.album()
                artist_name = track.artist()

                # Create a unique key for each album
                album_key = f"{album_name} - {artist_name}"

                # If we haven't processed this album yet
                if album_key not in albums_without_artwork:
                    # Check if track has artwork
                    if not has_cover_art(track):
                        albums_without_artwork[album_key] = {
                            'album': album_name,
                            'artist': artist_name
                        }
            except Exception as e:
                print(f"Error processing track: {e}")
                continue

        return albums_without_artwork

    except Exception as e:
        print(f"Error scanning library: {e}")
        return {}


def main():
    """Main function to run the artwork scanner"""
    print("Music Library Artwork Scanner with Image Fetch")
    print("==============================================")

    # Get albums without artwork
    albums_without_artwork = get_albums_without_artwork()

    # Initialize data list for output
    data = []

    # Create a DataFrame for display
    if albums_without_artwork:
        print(f"\nFound {len(albums_without_artwork)} albums without cover art:")

        # Ask user if they want to fetch artwork
        response = input("Do you want to search for and download artwork images? (y/n): ").lower().strip()

        if response == 'y' or response == 'yes':
            fetcher = ArtworkFetcher()
            successful_fetches = 0

            print(f"\nSearching for artwork for {len(albums_without_artwork)} albums...")
            print("Images will be saved to 'album_artwork' folder\n")

            for i, (key, info) in enumerate(albums_without_artwork.items(), 1):
                album = info['album']
                artist = info['artist']

                print(f"[{i}/{len(albums_without_artwork)}] ", end="")

                # Try to find and download artwork
                artwork_path = fetcher.find_artwork(artist, album)

                if artwork_path:
                    successful_fetches += 1
                    data.append({
                        'Album': album,
                        'Artist': artist,
                        'Artwork Status': 'Downloaded ✓',
                        'Image File': os.path.basename(artwork_path)
                    })
                else:
                    data.append({
                        'Album': album,
                        'Artist': artist,
                        'Artwork Status': 'Not Found ✗',
                        'Image File': ''
                    })

                # Small delay to be nice to APIs
                time.sleep(1)

            print(f"\n{'='*50}")
            print(f"Successfully downloaded artwork for {successful_fetches}/{len(albums_without_artwork)} albums")
            print(f"{'='*50}")

        else:
            # Just list albums without fetching
            for key, info in albums_without_artwork.items():
                data.append({
                    'Album': info['album'],
                    'Artist': info['artist'],
                    'Artwork Status': 'Missing',
                    'Image File': ''
                })

        # Create DataFrame
        df = pd.DataFrame(data)

        # Print results
        print(f"\nResults:")
        print(df.to_string(index=False))

        # Save to CSV (same as original)
        output_file = 'albums_without_cover_art.csv'
        df.to_csv(output_file, index=False)
        print(f"\nResults saved to '{output_file}'")

        if 'Downloaded ✓' in str(data):
            print(f"\nDownloaded artwork images are in the 'album_artwork' folder.")
            print("You can now manually add these images to your Music library by:")
            print("1. Right-clicking on albums in Music app")
            print("2. Selecting 'Get Info' → 'Artwork' tab")
            print("3. Dragging the downloaded image files into the artwork area")
    else:
        print("\nNo albums without cover art found!")


if __name__ == "__main__":
    main()