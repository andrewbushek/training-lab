"use client";

import { useState } from "react";
import { CourseLine } from "@/components/RaceProfile";
import { courseFits, courseFromGpx, MAX_COURSE_FILE } from "@/lib/course-file";
import type { SavedCourse } from "@/lib/types";

/** Add or remove a race's course file. The file is read here, and only its heights join the profile. */
export function CourseFile({ distanceKm, course, known = false, onChange }: { distanceKm: number; course?: SavedCourse | null; known?: boolean; onChange: (course: SavedCourse | null) => void }) {
  const [note, setNote] = useState("");
  const [failed, setFailed] = useState(false);
  const fits = course ? courseFits(course.distanceKm, distanceKm) : true;
  function say(text: string, problem = false) { setNote(text); setFailed(problem); }
  async function choose(input: HTMLInputElement) {
    const file = input.files?.[0];
    // Cleared so that choosing the same file again still counts.
    input.value = "";
    if (!file) return;
    try {
      if (file.size > MAX_COURSE_FILE) throw Error("Choose a course file smaller than 15 MB.");
      onChange(courseFromGpx(await file.text(), distanceKm));
      say("Course read. Save your changes to keep it.");
    } catch (problem) { say(problem instanceof Error ? problem.message : "Could not read that file.", true); }
  }
  return <div className="course-file">
    <h3>Course</h3>
    {course && fits ? <CourseLine course={course} distanceKm={distanceKm} /> : null}
    <p className="hint">{!fits ? "The race is a different distance now, so its course file no longer fits. Choose the file for the new distance."
      : course ? "From the file you added."
        : known ? "The app already has this course. Add a file only if you want to replace it."
          : "Add the race’s course file (GPX) to see its climbs and train for them. Look for it next to the course map on the race’s site."} The file is read on this device, and only heights are saved.</p>
    <div>
      <label className="btn-ghost"><span>{course ? "Replace the file" : "Choose a file"}</span><input type="file" aria-label="Choose a course file" onChange={(event) => void choose(event.target)} /></label>
      {course ? <button type="button" className="text-btn is-danger" onClick={() => { onChange(null); say("Course removed. Save your changes to finish."); }}>Remove</button> : null}
    </div>
    {note ? <p className={failed ? "error" : "hint"} role={failed ? "alert" : "status"}>{note}</p> : null}
  </div>;
}
