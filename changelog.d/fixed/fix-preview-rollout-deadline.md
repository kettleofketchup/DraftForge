- Preview environments: the seed init container no longer connects to Redis, so a slow
  or unreachable Redis can no longer stall seeding past the rollout deadline (chart 0.5.2).
