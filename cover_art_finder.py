#!/usr/bin/env python3
"""
Cover Art Finder Web Interface
Reads CSV of missing artwork albums and displays potential cover art options from the web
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
from PIL import Image
from flask import Flask, render_template, request, redirect, url_for, flash, send_file, jsonify
from markupsafe import Markup
import pandas as pd
from urllib.parse import quote_plus

# Configuration
CSV_FILE = 'albums_without_cover_art.csv'
SEARCH_API_URL = "https://itunes.apple.com/search"
SEARCH_LIMIT = 5  # Number of results to fetch per album
STATIC_FOLDER = 'static'
CACHE_FOLDER = f'{STATIC_FOLDER}/cache'
APPLIED_ARTWORK_FILE = f"{CACHE_FOLDER}/applied_artwork.json"

# Initialize Flask app
app = Flask(__name__)
app.secret_key = 'music_artwork_finder_secret_key'  # For flash messages

# Ensure cache directory exists
os.makedirs(CACHE_FOLDER, exist_ok=True)

# Initialize applied artwork tracking
if not os.path.exists(APPLIED_ARTWORK_FILE):
    with open(APPLIED_ARTWORK_FILE, 'w') as f:
        json.dump({}, f)

def search_cover_art(artist, album):
    """
    Search for album cover art using iTunes API
    
    Args:
        artist (str): Artist name
        album (str): Album name
        
    Returns:
        list: List of potential artwork URLs and metadata
    """
    try:
        # Create a search query
        query = f"{artist} {album}"
        params = {
            'term': query,
            'entity': 'album',
            'limit': SEARCH_LIMIT,
            'media': 'music'
        }
        
        # Make the request
        response = requests.get(SEARCH_API_URL, params=params)
        data = response.json()
        
        results = []
        for item in data.get('results', []):
            results.append({
                'artist': item.get('artistName', ''),
                'album': item.get('collectionName', ''),
                'artwork_url': item.get('artworkUrl100', '').replace('100x100', '600x600'),
                'release_date': item.get('releaseDate', ''),
                'genre': item.get('primaryGenreName', '')
            })
        
        return results
    except Exception as e:
        print(f"Error searching for cover art: {e}")
        return []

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
    Find cover art for all albums in the CSV and cache the results
    
    Returns:
        dict: Dictionary mapping album keys to potential cover art
    """
    cache_file = f"{CACHE_FOLDER}/artwork_cache.json"
    
    # If cache exists, load it
    if os.path.exists(cache_file):
        with open(cache_file, 'r') as f:
            return json.load(f)
    
    albums = load_albums_from_csv()
    artwork_results = {}
    
    for i, album_info in enumerate(albums):
        album_name = album_info['Album']
        artist_name = album_info['Artist']
        
        print(f"Searching for artwork ({i+1}/{len(albums)}): {album_name} by {artist_name}")
        
        album_key = f"{album_name} - {artist_name}"
        results = search_cover_art(artist_name, album_name)
        
        artwork_results[album_key] = {
            'album': album_name,
            'artist': artist_name,
            'results': results
        }
    
    # Save results to cache
    with open(cache_file, 'w') as f:
        json.dump(artwork_results, f)
    
    return artwork_results

def get_applied_artwork():
    """
    Get the list of albums that have already had artwork applied

    Returns:
        dict: Dictionary of album keys with applied artwork
    """
    if os.path.exists(APPLIED_ARTWORK_FILE):
        with open(APPLIED_ARTWORK_FILE, 'r') as f:
            return json.load(f)
    return {}

def mark_artwork_applied(album_key, artwork_url):
    """
    Mark an album as having had artwork applied
    
    Args:
        album_key (str): The album key
        artwork_url (str): The URL of the applied artwork
    """
    applied = get_applied_artwork()
    applied[album_key] = {
        'url': artwork_url,
        'timestamp': pd.Timestamp.now().isoformat()
    }
    with open(APPLIED_ARTWORK_FILE, 'w') as f:
        json.dump(applied, f)


def apply_artwork(album_name, artist_name, artwork_url, force_reapply=False):
    """
    Apply artwork to an album in the Music/iTunes library using multiple fallback approaches.

    Args:
        album_name (str): Name of the album
        artist_name (str): Name of the artist
        artwork_url (str): URL of the artwork to apply
        force_reapply (bool): If True, will reapply the artwork even if it already exists

    Returns:
        bool: True if successful, False otherwise
    """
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

        # Approach 1: Try the legacy iTunes-style method
        applescript_v1 = f'''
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

        # Try Approach 1
        result = subprocess.run(['osascript', '-e', applescript_v1],
                                capture_output=True, text=True, timeout=30)

        if result.returncode == 0 and result.stdout.strip() == "success":
            print(f"Successfully applied artwork (method 1) to '{album_name}' by '{artist_name}'")
            os.remove(desktop_path)
            return True

        print(f"Method 1 failed: {result.stdout.strip()}")

        # Approach 2: Try with different image format handling
        applescript_v2 = f'''
        tell application "Music"
            set foundTracks to (every track whose album is "{safe_album}" and artist is "{safe_artist}")

            if (count of foundTracks) > 0 then
                set theTrack to item 1 of foundTracks

                try
                    -- Try to use the artwork property directly
                    set theFile to POSIX file "{desktop_path}"
                    tell theTrack
                        set its artwork to (read theFile)
                    end tell
                    return "success"
                on error errMsg1
                    try
                        -- Alternative approach using different data type
                        set imageData to (read theFile as «class JPEGfFDF»)
                        set artwork of theTrack to imageData
                        return "success"
                    on error errMsg2
                        return "error: " & errMsg1 & " | " & errMsg2
                    end try
                end try
            else
                return "no_tracks_found"
            end if
        end tell
        '''

        result = subprocess.run(['osascript', '-e', applescript_v2],
                                capture_output=True, text=True, timeout=30)

        if result.returncode == 0 and result.stdout.strip() == "success":
            print(f"Successfully applied artwork (method 2) to '{album_name}' by '{artist_name}'")
            os.remove(desktop_path)
            return True

        print(f"Method 2 failed: {result.stdout.strip()}")

        # Approach 3: Try using System Events to automate the Music app GUI
        applescript_v3 = f'''
        tell application "Music"
            activate
            set foundTracks to (every track whose album is "{safe_album}" and artist is "{safe_artist}")

            if (count of foundTracks) > 0 then
                set theTrack to item 1 of foundTracks
                reveal theTrack
                delay 1

                tell application "System Events"
                    tell process "Music"
                        -- Right-click on the selected track
                        click theTrack
                        delay 0.5
                        key code 36 using command down -- Cmd+Enter to get info
                        delay 1

                        -- Look for the artwork area and try to set it
                        try
                            -- This is a simplified approach - may need GUI scripting
                            return "gui_method_attempted"
                        on error
                            return "gui_method_failed"
                        end try
                    end tell
                end tell
            else
                return "no_tracks_found"
            end if
        end tell
        '''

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
            # Remove the album from the applied artwork dictionary
            del applied_artwork[album_key]

            # Save the updated dictionary
            with open(APPLIED_ARTWORK_FILE, 'w') as f:
                json.dump(applied_artwork, f)

            flash(f'Artwork status cleared. You can now apply new artwork.', 'success')
        else:
            flash('This album is not marked as having artwork applied.', 'info')

        # Redirect back to the referrer page or album detail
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
        # Download the image
        response = requests.get(artwork_url)
        if response.status_code != 200:
            flash('Failed to download artwork', 'error')
            return redirect(url_for('album_detail', album_key=album_key))

        # Clean up filename for safe file naming
        safe_album = re.sub(r'[^\w\s-]', '', album_info['album']).strip()
        safe_artist = re.sub(r'[^\w\s-]', '', album_info['artist']).strip()
        filename = f"{safe_artist} - {safe_album}.jpg"

        # Create the image file
        with Image.open(io.BytesIO(response.content)) as img:
            # Convert to RGB if necessary
            if img.mode in ('RGBA', 'LA', 'P'):
                img = img.convert('RGB')

            # Save to a temporary file for download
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
        desktop_path = os.path.expanduser(f"~/Desktop/{filename}")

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