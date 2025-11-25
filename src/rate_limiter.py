"""
API Rate Limiter with Redis backend.
Implements sliding window rate limiting with different tiers.
"""
import asyncio
import time
from datetime import datetime, timedelta
from typing import Dict, Optional, Tuple
import hashlib


class RateLimiter:
    """
    Rate limiter supporting multiple tiers with Redis backend.
    Uses sliding window algorithm for accurate rate limiting.
    """
    
    TIERS = {
        'free': {'requests': 100, 'window': 3600},      # 100 req/hour
        'basic': {'requests': 1000, 'window': 3600},     # 1000 req/hour
        'premium': {'requests': 10000, 'window': 3600},  # 10k req/hour
        'enterprise': {'requests': 100000, 'window': 3600}  # 100k req/hour
    }
    
    def __init__(self, redis_client=None):
        """Initialize rate limiter with optional Redis client."""
        self.redis_client = redis_client
        self.local_cache = {}  # Fallback when Redis unavailable
        self.cache_ttl = 300  # 5 minutes local cache
        
    def _generate_key(self, user_id: str, tier: str) -> str:
        """Generate Redis key for user rate limit tracking."""
        # Hash user_id for privacy
        user_hash = hashlib.sha256(user_id.encode()).hexdigest()[:16]
        return f"ratelimit:{tier}:{user_hash}"
    
    async def check_rate_limit(
        self, 
        user_id: str, 
        tier: str = 'free',
        ip_address: Optional[str] = None
    ) -> Tuple[bool, Dict]:
        """
        Check if request is within rate limit.
        
        Returns: (allowed, info_dict)
        """
        if tier not in self.TIERS:
            return False, {'error': 'Invalid tier', 'tier': tier}
        
        limits = self.TIERS[tier]
        key = self._generate_key(user_id, tier)
        current_time = time.time()
        window_start = current_time - limits['window']
        
        # Try Redis first, fall back to local cache
        try:
            if self.redis_client:
                count = await self._check_redis(key, window_start, current_time)
            else:
                count = self._check_local_cache(key, window_start, current_time)
        except Exception as e:
            # Redis failure - use degraded mode
            return await self._degraded_mode_check(user_id, tier, ip_address)
        
        allowed = count < limits['requests']
        
        if allowed:
            await self._record_request(key, current_time)
        
        # Calculate reset time
        reset_time = current_time + limits['window']
        
        info = {
            'allowed': allowed,
            'tier': tier,
            'limit': limits['requests'],
            'remaining': max(0, limits['requests'] - count - (1 if allowed else 0)),
            'reset_at': reset_time,
            'retry_after': None if allowed else int(reset_time - current_time)
        }
        
        return allowed, info
    
    async def _check_redis(self, key: str, window_start: float, current_time: float) -> int:
        """Check request count in Redis using sorted set."""
        # Remove old entries outside window
        await self.redis_client.zremrangebyscore(key, 0, window_start)
        
        # Count requests in current window
        count = await self.redis_client.zcard(key)
        
        return count
    
    def _check_local_cache(self, key: str, window_start: float, current_time: float) -> int:
        """Fallback: check request count in local cache."""
        if key not in self.local_cache:
            self.local_cache[key] = []
        
        # Remove old entries
        self.local_cache[key] = [
            ts for ts in self.local_cache[key] 
            if ts > window_start
        ]
        
        return len(self.local_cache[key])
    
    async def _record_request(self, key: str, timestamp: float):
        """Record a request in Redis or local cache."""
        if self.redis_client:
            # Use current timestamp as score and member
            await self.redis_client.zadd(key, {str(timestamp): timestamp})
            # Set expiry on the key
            await self.redis_client.expire(key, 7200)  # 2 hours
        else:
            if key not in self.local_cache:
                self.local_cache[key] = []
            self.local_cache[key].append(timestamp)
    
    async def _degraded_mode_check(
        self, 
        user_id: str, 
        tier: str,
        ip_address: Optional[str]
    ) -> Tuple[bool, Dict]:
        """
        Degraded mode when Redis is unavailable.
        Falls back to IP-based rate limiting if available.
        """
        if ip_address:
            # Use IP-based limiting with stricter limits
            limits = self.TIERS.get(tier, self.TIERS['free'])
            degraded_limit = limits['requests'] // 10  # 10x stricter
            
            key = f"degraded:ip:{ip_address}"
            current_time = time.time()
            window_start = current_time - limits['window']
            
            count = self._check_local_cache(key, window_start, current_time)
            allowed = count < degraded_limit
            
            if allowed:
                if key not in self.local_cache:
                    self.local_cache[key] = []
                self.local_cache[key].append(current_time)
            
            return allowed, {
                'allowed': allowed,
                'degraded_mode': True,
                'reason': 'Redis unavailable',
                'limit': degraded_limit,
                'remaining': max(0, degraded_limit - count - (1 if allowed else 0))
            }
        else:
            # No IP available, allow with warning
            return True, {
                'allowed': True,
                'degraded_mode': True,
                'warning': 'Rate limiting unavailable',
                'reason': 'Redis unavailable and no IP address'
            }
    
    async def reset_user_limit(self, user_id: str, tier: str = 'free') -> bool:
        """Reset rate limit for a user (admin function)."""
        key = self._generate_key(user_id, tier)
        
        if self.redis_client:
            try:
                await self.redis_client.delete(key)
                return True
            except Exception:
                return False
        else:
            if key in self.local_cache:
                del self.local_cache[key]
            return True
    
    async def get_user_stats(self, user_id: str, tier: str = 'free') -> Dict:
        """Get current usage statistics for a user."""
        key = self._generate_key(user_id, tier)
        limits = self.TIERS.get(tier, self.TIERS['free'])
        current_time = time.time()
        window_start = current_time - limits['window']
        
        try:
            if self.redis_client:
                count = await self._check_redis(key, window_start, current_time)
            else:
                count = self._check_local_cache(key, window_start, current_time)
            
            return {
                'user_id_hash': self._generate_key(user_id, tier).split(':')[-1],
                'tier': tier,
                'requests_used': count,
                'requests_limit': limits['requests'],
                'window_seconds': limits['window'],
                'percentage_used': (count / limits['requests']) * 100
            }
        except Exception as e:
            return {
                'error': str(e),
                'tier': tier
            }
    
    def upgrade_tier(self, current_tier: str) -> Optional[str]:
        """Suggest next tier upgrade based on current tier."""
        tier_order = ['free', 'basic', 'premium', 'enterprise']
        
        if current_tier not in tier_order:
            return None
        
        current_index = tier_order.index(current_tier)
        
        if current_index >= len(tier_order) - 1:
            return None  # Already at highest tier
        
        return tier_order[current_index + 1]