# Apple Music Artwork scanner

Utilities to help find missing artwork for Apple Music

Apple Music is regularly unable to find/apply artwork to albums with the regular 'Get Album Artwork' option

## artwork_scanner.py

This utility will search your Apple Music library for albums without artwork, reporting at 5% increments. 

It will optionally search various online resources, such as Apple Music (iTunes), MusicBrainz, Deezer and lastfm for artwork and download it to the _album_artwork_ directory. Only one album cover per album is downloaded.

Note that some of these services need an API key

A CSV file (albums_without_cover_art.csv) is generated with the list of albums/artists with missing artwork

## cover_art_finder

This utility uses the CSV file to generate a webpage of albums with missing artwork, and will (also) search  various services for album art and display. Multiple albums covers are downloaded and different ones can be selected.

Upon selection the album art is downloaded to the _album_artwork_ directory.

There is code to attempt to apply the artwork directly to Apple Music, but no successful strategy has been found

# Further development

These utilities have mostly solved my immediate needs, so I'm not expecting much if any futher development, but they may be useful for others

There is a reasonable amount of overlap in functionality between the two utilities and they could reasonably be combined or refactored into separate concerns

# Apple Music integration

Claude suggested a number of strategies for applying artwork to Apple Music, but none were successful - its unclear why, although I suspect this is not something actively supported outside of the Apple Music app itself.

One option is to apply the album art directly to the MP3 files - I decided against this, but it likely a viable option.

With artwork available locally, it was reasonable to apply the missing artwork by hand.

# Notes

Developed with Claude Sonnet 4

## Initial prompt

My Apple Music database on my Mac has missing cover art which it can't automatically find.

I'd like us to write some software to be able to address this

I'd like some code in Python that does the following

Determines which albums don't have any cover art and displays a list of them

Finds candidate cover art on the web for the missing albums

Displays a list of albums and suggested cover art

Lets me either select to apply art to an album or not

If there are multiple options for art for an album, I should be able to dive further in to see the selections and chose the one I want

We should do these as incremental steps to validate this works, so lets start with step 1.

Code should ideally be in python
