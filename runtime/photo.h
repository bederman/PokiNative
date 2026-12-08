// The game's photo album: nn::album::SaveCurrentScreenshot (ov_offline.c) asks for the next presented frame, and
// boot.c captures it as a full-size PNG. The folder defaults to the system's picture folder, or photos inside the
// profile when there is none; TOTK_PHOTOS_DIR (the ini's PHOTOS_DIR) moves it.
#pragma once

#include <stddef.h>

void rt_photo_request(void);                        // the album asked for a photo; the next present takes it
int rt_photo_pending(void);                         // one present consumes the request
void rt_photo_dir(char *out, size_t n);             // the photo folder: TOTK_PHOTOS_DIR, else the system's picture
                                                    // folder, else photos in the profile
void rt_photo_path(const char *dir, char *out, size_t n); // the pokinative_YYYY-MM-DD_HH-MM-SS.png path in dir,
                                                          // named for the local time of the save
