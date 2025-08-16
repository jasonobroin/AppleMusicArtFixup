#!/usr/bin/env python3
"""
Music Library Artwork Scanner
Finds albums in your Music/iTunes library that are missing cover art
"""

import sys
import os
import pandas as pd
from datetime import datetime

try:
    import appscript
except ImportError:
    print("Required package 'appscript' not found.")
    print("Please install it using: pip install appscript")
    sys.exit(1)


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
    print("Music Library Artwork Scanner")
    print("----------------------------")

    # Get albums without artwork
    albums_without_artwork = get_albums_without_artwork()

    # Initialize data list for output
    data = []

    # Create a DataFrame for display
    if albums_without_artwork:
        for key, info in albums_without_artwork.items():
            data.append({
                'Album': info['album'],
                'Artist': info['artist']
            })

        # Create DataFrame
        df = pd.DataFrame(data)

        # Print results
        print(f"\nFound {len(albums_without_artwork)} albums without cover art:")
        print(df.to_string(index=False))

        # Save to CSV
        output_file = 'albums_without_cover_art.csv'
        df.to_csv(output_file, index=False)
        print(f"\nResults saved to '{output_file}'")
    else:
        print("\nNo albums without cover art found!")


if __name__ == "__main__":
    main()
