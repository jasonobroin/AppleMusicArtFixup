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
from flask import Flask, render_template, request, redirect, url_for
import pandas as pd
from urllib.parse import quote_plus

# Configuration
CSV_FILE = 'albums_without_cover_art.csv'
SEARCH_API_URL = "https://itunes.apple.com/search"
SEARCH_LIMIT = 5  # Number of results to fetch per album
STATIC_FOLDER = 'static'
CACHE_FOLDER = f'{STATIC_FOLDER}/cache'

# Initialize Flask app
app = Flask(__name__)

# Ensure cache directory exists
os.makedirs(CACHE_FOLDER, exist_ok=True)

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

@app.route('/')
def index():
    """Homepage route - displays all albums with missing artwork and found options"""
    artwork_results = find_all_cover_art()
    return render_template('index.html', artwork_results=artwork_results)

@app.route('/album/<path:album_key>')
def album_detail(album_key):
    """Album detail page - shows all artwork options for a specific album"""
    artwork_results = find_all_cover_art()
    album_info = artwork_results.get(album_key)
    
    if not album_info:
        return redirect(url_for('index'))
    
    return render_template('album_detail.html', album_key=album_key, album_info=album_info)

def create_templates():
    """Create HTML templates for the web interface"""
    os.makedirs('templates', exist_ok=True)
    
    # Create base template
    with open('templates/base.html', 'w') as f:
        f.write('''<!DOCTYPE html>
<html>
<head>
    <title>{% block title %}Album Artwork Finder{% endblock %}</title>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <style>
        body { font-family: Arial, sans-serif; max-width: 1200px; margin: 0 auto; padding: 20px; }
        h1 { color: #333; }
        .albums { display: grid; grid-template-columns: repeat(auto-fill, minmax(300px, 1fr)); gap: 20px; }
        .album { border: 1px solid #ddd; border-radius: 5px; padding: 15px; }
        .album img { max-width: 100%; height: auto; display: block; margin-bottom: 10px; }
        .album-title { font-weight: bold; font-size: 18px; margin-bottom: 5px; }
        .album-artist { color: #555; margin-bottom: 10px; }
        .no-artwork { background-color: #f8f8f8; padding: 30px; text-align: center; color: #999; }
        .detail-view .artwork-options { display: grid; grid-template-columns: repeat(auto-fill, minmax(250px, 1fr)); gap: 20px; }
        .artwork-option { border: 1px solid #ddd; border-radius: 5px; padding: 15px; }
        .artwork-option img { max-width: 100%; height: auto; }
        .artwork-metadata { margin-top: 10px; font-size: 14px; color: #555; }
        .back-link { display: inline-block; margin-bottom: 20px; color: #007bff; text-decoration: none; }
        .back-link:hover { text-decoration: underline; }
    </style>
</head>
<body>
    <h1>Album Artwork Finder</h1>
    {% block content %}{% endblock %}
</body>
</html>''')
    
    # Create index template
    with open('templates/index.html', 'w') as f:
        f.write('''{% extends "base.html" %}
{% block content %}
    <p>Found {{ artwork_results|length }} albums missing cover art.</p>
    
    <div class="albums">
        {% for album_key, info in artwork_results.items() %}
            <div class="album">
                <div class="album-title">{{ info.album }}</div>
                <div class="album-artist">{{ info.artist }}</div>
                {% if info.results and info.results|length > 0 %}
                    <img src="{{ info.results[0].artwork_url }}" alt="{{ info.album }} cover">
                    <a href="{{ url_for('album_detail', album_key=album_key) }}">View {{ info.results|length }} artwork options</a>
                {% else %}
                    <div class="no-artwork">No artwork found</div>
                {% endif %}
            </div>
        {% endfor %}
    </div>
{% endblock %}''')
    
    # Create album detail template
    with open('templates/album_detail.html', 'w') as f:
        f.write('''{% extends "base.html" %}
{% block title %}{{ album_info.album }} - Artwork Options{% endblock %}
{% block content %}
    <a href="{{ url_for('index') }}" class="back-link">← Back to all albums</a>
    
    <h2>{{ album_info.album }}</h2>
    <h3>{{ album_info.artist }}</h3>
    
    <div class="detail-view">
        {% if album_info.results and album_info.results|length > 0 %}
            <div class="artwork-options">
                {% for artwork in album_info.results %}
                    <div class="artwork-option">
                        <img src="{{ artwork.artwork_url }}" alt="{{ album_info.album }} cover">
                        <div class="artwork-metadata">
                            <div><strong>Album:</strong> {{ artwork.album }}</div>
                            <div><strong>Artist:</strong> {{ artwork.artist }}</div>
                            {% if artwork.release_date %}
                                <div><strong>Released:</strong> {{ artwork.release_date[:4] }}</div>
                            {% endif %}
                            {% if artwork.genre %}
                                <div><strong>Genre:</strong> {{ artwork.genre }}</div>
                            {% endif %}
                        </div>
                    </div>
                {% endfor %}
            </div>
        {% else %}
            <p>No artwork options found for this album.</p>
        {% endif %}
    </div>
{% endblock %}''')

def main():
    """Main function to run the artwork finder web interface"""
    print("Cover Art Finder Web Interface")
    print("-----------------------------")
    
    # Check if CSV exists
    if not os.path.exists(CSV_FILE):
        print(f"Error: CSV file '{CSV_FILE}' not found.")
        print("Please run artwork_scanner.py first to generate the CSV.")
        sys.exit(1)
    
    # Create templates
    create_templates()
    
    # Ensure static folders exist
    os.makedirs(STATIC_FOLDER, exist_ok=True)
    
    print("Starting web server...")
    print("Open http://127.0.0.1:5000/ in your browser to view the results")
    app.run(debug=True)

if __name__ == "__main__":
    main()