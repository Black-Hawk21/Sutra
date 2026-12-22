-- Edges usable at :t, with INDEPENDENT source counts per tier
SELECT e.edge_id, e.src, e.rel, e.dst, e.sign, e.origin, v.tier, v.stance,
       COUNT(DISTINCT v.origin_id) AS independent_sources
FROM edge e
JOIN edge_evidence v ON v.edge_id = e.edge_id
WHERE v.known_from <= :t                                   -- we knew it
  AND e.valid_from <= CAST(:t AS DATE)                     -- it was true
  AND (e.valid_to IS NULL OR e.valid_to > CAST(:t AS DATE))
  AND NOT EXISTS (SELECT 1 FROM edge_closure c             -- and we had not yet
                  WHERE c.edge_id = e.edge_id              -- learned that it ended
                    AND c.known_from <= :t
                    AND c.valid_to <= CAST(:t AS DATE))
GROUP BY e.edge_id, e.src, e.rel, e.dst, e.sign, e.origin, v.tier, v.stance;
