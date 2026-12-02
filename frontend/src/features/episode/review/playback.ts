/** A bounded preview uses the same media element as the full episode player. */
export interface PlaybackRequest {
  seconds: number;
  endSeconds?: number;
  play?: boolean;
}
export interface PlaybackPosition {
  seconds: number;
  playing: boolean;
}
