"""Rodapé do boletim regular: conselhos de rotina desativados."""
import math

def number(x):
    return isinstance(x,(int,float)) and not isinstance(x,bool) and math.isfinite(x)

def tips(locations):
    """Mantém a interface dos renderizadores sem conselhos no boletim."""
    return []
