from typing import List, Dict, Any, Optional
from decimal import Decimal

from django.utils.translation import gettext as _


class RecommendationPresenter:
    """
    Prepares recommendation data for API responses.
    
    Responsibilities:
        - Enrich worker objects with recommendation metadata
        - Generate human-readable explanations
        - Format response structure
    """
    
    @staticmethod
    def prepare_worker_data(results: List[Dict[str, Any]]) -> tuple[List, List[str]]:
        """
        Enrich worker objects with recommendation metadata.
        
        Args:
            results: List of dicts with 'worker', 'score', 'explanation' keys
            
        Returns:
            Tuple of (enriched_workers, worker_ids)
        """
        recommendations_data = []
        worker_ids = []
        
        for result in results:
            worker = result['worker']
            worker_ids.append(str(worker.id))
            
            # Store complete recommendation data as private attribute
            worker._recommendation_data = {
                'score': result['score'],
                'relevance_percentage': result['relevance_percentage'],
                'matched_keywords': result['explanation'].get('matched_keywords', []),
                'distance_km': result['explanation'].get('distance_km'),
                'distance_factor': result['explanation'].get('distance_factor'),
                'normalized_score': result.get('normalized_score', result['score']),
            }
            
            # Add flat fields for frontend compatibility
            worker.recommendation_score = result['relevance_percentage']
            worker.matched_keywords = result['explanation'].get('matched_keywords', [])
            
            # Generate human-readable explanation
            worker.explanation = RecommendationPresenter._build_explanation(result)
            
            recommendations_data.append(worker)
        
        return recommendations_data, worker_ids
    
    @staticmethod
    def _build_explanation(result: Dict[str, Any]) -> str:
        """
        Build human-readable explanation from ML result.
        
        Args:
            result: Dict with 'relevance_percentage', 'explanation' keys
            
        Returns:
            String like "87% relevante - coincide con: fuga, agua - a 2.5km", or
            "49% relevante - coincide por su oficio - a 2.5km" for who is in the
            hybrid list for their trade and shares no word with the query
        """
        relevance_pct = result['relevance_percentage']
        keywords = result['explanation'].get('matched_keywords', [])
        trade_boost = result['explanation'].get('score_breakdown', {}).get('profession_boost', 0)
        distance = result['explanation'].get('distance_km')
        
        explanation_parts = []
        
        if relevance_pct > 0:
            explanation_parts.append(_("{percentage} relevante").format(percentage=f"{relevance_pct:.0f}%"))
        
        if keywords:
            keywords_str = ', '.join(keywords[:3])  # Max 3 keywords
            explanation_parts.append(_("coincide con: {keywords}").format(keywords=keywords_str))
        elif trade_boost > 0:
            # It says what matched, not what the person needs: the engine can read
            # the wrong trade in the query, and this is still true then
            explanation_parts.append(_("coincide por su oficio"))
        
        if distance is not None:
            explanation_parts.append(_("a {distance}km").format(distance=f"{distance:.1f}"))
        
        return " - ".join(explanation_parts) if explanation_parts else _("Recomendado por filtros")
    
    @staticmethod
    def build_response(
        query: str,
        processed_query: str,
        strategy: str,
        recommendations_serialized: List[Dict],
        elapsed_ms: float,
        cache_hit: bool,
        log_id: str,
        spelling_corrections: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        """
        Build the final API response structure.
        
        Args:
            query: Original search query
            processed_query: Preprocessed query
            strategy: Strategy used (tfidf/fallback/hybrid)
            recommendations_serialized: Serialized worker data
            elapsed_ms: Response time in milliseconds
            cache_hit: Whether result came from cache
            log_id: UUID of the recommendation log
            spelling_corrections: Words of the query that were corrected
                before searching ({"electrisista": "electricista"})
            
        Returns:
            Complete API response dict
        """
        return {
            'query': query,
            'spelling_corrections': spelling_corrections or {},
            'processed_query': processed_query,
            'strategy_used': strategy,
            'total_results': len(recommendations_serialized),
            'recommendations': recommendations_serialized,
            'performance_ms': round(elapsed_ms, 2),
            'cache_hit': cache_hit,
            'log_id': log_id,
        }
