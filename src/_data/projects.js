// Lists every projects/<slug>/project.json that has generated data, so
// src/projects.njk can build one page per project at /<slug>/.
const fs = require("fs");
const path = require("path");

const ROOT = path.resolve(__dirname, "..", "..");
const PROJECTS_DIR = path.join(ROOT, "projects");
const DATA_DIR = path.join(ROOT, "metrics_data", "data");

function latestSnapshot(slug) {
  const dir = path.join(DATA_DIR, slug);
  if (!fs.existsSync(dir)) return null;
  // Files are named metrics_<start>_to_<end>.json, so the last one sorted
  // by name is the one with the latest end date.
  const files = fs
    .readdirSync(dir)
    .filter((f) => /^metrics_\d{4}-\d{2}-\d{2}_to_\d{4}-\d{2}-\d{2}\.json$/.test(f))
    .sort((a, b) => a.slice(-15).localeCompare(b.slice(-15)) || a.localeCompare(b));
  return files.length ? files[files.length - 1] : null;
}

module.exports = function () {
  if (!fs.existsSync(PROJECTS_DIR)) return [];

  return fs
    .readdirSync(PROJECTS_DIR, { withFileTypes: true })
    .filter((entry) => entry.isDirectory())
    .map((entry) => {
      const slug = entry.name;
      const configPath = path.join(PROJECTS_DIR, slug, "project.json");
      if (!fs.existsSync(configPath)) return null;
      const config = JSON.parse(fs.readFileSync(configPath, "utf-8"));

      const dataFile = config.data_file || latestSnapshot(slug);
      if (!dataFile) {
        console.warn(`[year-in-review] Skipping projects/${slug}: no data in metrics_data/data/${slug}/`);
        return null;
      }
      const endYear = (dataFile.match(/_to_(\d{4})-/) || [])[1];

      return {
        slug,
        name: config.display_name || slug,
        eyebrow: config.eyebrow || "",
        description: config.description || `${config.display_name || slug} Year in Review`,
        year: String(config.year || endYear || new Date().getFullYear()),
        showLocations: config.show_locations !== false,
        dataFile,
      };
    })
    .filter(Boolean);
};
