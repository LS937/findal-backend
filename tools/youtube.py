import os

from langchain_core.tools import tool
from googleapiclient.discovery import build
from youtube_transcript_api import YouTubeTranscriptApi
from youtube_transcript_api._errors import TranscriptsDisabled, NoTranscriptFound

predermined_channels: list[str] = [
    "UCn7DATpF0Nk-YJmjw4gMwfg",  # Trakin Tech English
    "UCKk9JCBLDy6bOp5cUAQYrUQ",  # Sillycorns
    "UCdp6GUwjKscp5ST4M4WgIpw",  # Tech Wiser
]

# @tool
def search_youtube_videos(query: str, max_results_per_channel: int = 2):
    """
    Searches predetermined YouTube channels for recent videos about a specific product.

    Args:
        query: The query to search for
        max_results_per_channel: Maximum number of videos to return per channel (default: 3)

    Returns:
        A list of dictionaries containing video information from all channels
    """

    try:
        youtube = build('youtube', 'v3', developerKey=os.getenv("YOUTUBE_API_KEY"))
        all_results = []

        for channel_id in predermined_channels:
            try:
                # Google YouTube Data API has no explicit "exclude Shorts" flag.
                # We deterministically exclude short-form results by querying only:
                # - medium (4-20 min)
                # - long (>20 min)
                # Ref: search.list -> videoDuration.
                channel_videos = []
                seen_video_ids = set()

                for duration in ["medium", "long"]:
                    if len(channel_videos) >= max_results_per_channel:
                        break

                    search_response = youtube.search().list(
                        q=query,
                        channelId=channel_id,
                        part="id,snippet",
                        maxResults=max_results_per_channel,
                        order="date",
                        type="video",
                        videoDuration=duration,
                    ).execute()

                    for item in search_response.get("items", []):
                        video_id = item.get("id", {}).get("videoId")
                        if not video_id or video_id in seen_video_ids:
                            continue
                        seen_video_ids.add(video_id)
                        channel_videos.append(item)
                        if len(channel_videos) >= max_results_per_channel:
                            break

                channel_response = youtube.channels().list(
                    id=channel_id,
                    part="snippet"
                ).execute()

                channel_name = channel_response['items'][0]['snippet']['title'] if channel_response['items'] else "Unknown Channel"

                if channel_videos:
                    for item in channel_videos:
                        video_info = {
                            'video_id': item['id']['videoId'],
                            'title': item['snippet']['title'],
                            'channel_name': channel_name
                        }

                        all_results.append(video_info)

                else:
                    all_results.append({
                        'channel_name': channel_name,
                        'channel_id': channel_id,
                        'message':  f'No videos found for "{query}" on {channel_name}'
                    })
            except Exception as channel_error:
                all_results.append({
                    'channel_id': channel_id,
                    'error': f'Error searching channel {channel_name}'
                })

        if not all_results:
            return f'No videos found for {query} across any predetermined channels'

        print(all_results)    
        return all_results

    except Exception as error:
        return f"Error accessing the youtube api: {str(error)}"    


@tool
def get_transcript(video_id: str):
    """
    Extracts the transcript/captions from a YouTube video.
    
     Args:
        video_id: The YouTube video ID (e.g., "dQw4w9WgXcQ")
    
    Returns:
        The full transcript text or an error message if unavailable
    """

    try:
        ytt_api = YouTubeTranscriptApi()
        transcript_list = ytt_api.fetch(video_id, languages=["en", "hi"])

        full_transcript = ""
        if(transcript_list.language_code == "hi"):
            full_transcript = " ".join(segment.text.translate('en') for segment in transcript_list)
        else:
            full_transcript = " ".join(segment.text for segment in transcript_list)


        return {
            'video_id': video_id,
            'transcript': full_transcript
        }
    except TranscriptsDisabled:
        return f'Transcripts are disabled for video ID {video_id}'

    except NoTranscriptFound:
        return f'No transcript/captions available for video ID {video_id}'

    except Exception as e:
        return f'Error retrieving transcript for video ID {video_id} due to {e}'

