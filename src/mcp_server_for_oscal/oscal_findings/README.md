# oscal_findings

`findings.json` lists the accepted findings about the bundled NIST OSCAL sources: places where
two sources disagree, where one source contradicts itself, where a source is stricter than a
standard it names, or where it is silent on a point that changes results (#65).

It is the server's own analysis, not a NIST file. `hatch run find-nist-defects` writes it from
`data/nist_findings/candidates.json` (detector output) and `data/nist_findings/reviews.yaml` (a
person's decision on each candidate). It records the OSCAL release and the SHA-256 of each NIST
file the detectors read; at startup the server checks those digests against the bundled NIST
files and exits with status 2 if they differ.

Do not edit these files by hand: change `reviews.yaml` and run `hatch run find-nist-defects`,
then `hatch run rehash`.
