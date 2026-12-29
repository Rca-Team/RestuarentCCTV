# samples/

Drop test videos here (MP4/AVI) and run the app on them:

    VIDEO_SOURCE=samples/lunch.mp4 WAIT_ALERT_SEC=30 CLEAN_ALERT_SEC=20 ./run_simulator.sh      # Linux/macOS
    set VIDEO_SOURCE=samples\lunch.mp4 && run_simulator.bat              # Windows

Then open the Zone Editor (Settings tab) to draw the 6 table polygons on a frame of this video.
Video files are git-ignored.

`pedestrian_test.avi` is OpenCV's public pedestrian test clip (real street footage, NOT a restaurant). Use it only to check that
detection/tracking/zones work end to end:  `./run_real.sh samples/pedestrian_test.avi`

Real food-court check (Pexels license, video is not committed):

    bash backend/scripts/fetch_foodcourt_clip.sh
    cd backend && python scripts/analyze_video.py ../samples/pexels_foodcourt_a.mp4 \
      --zones config/foodcourt_zones.json --truth config/foodcourt_truth.csv \
      --model yolov8s.pt --grace 2

Source: https://www.pexels.com/video/bustling-indoor-food-court-with-diverse-crowd-34783543/
