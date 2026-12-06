import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.tsx'
import { FavoritesProvider } from './Favorites.tsx'
import { SelectionProvider } from './Selection.tsx'
import { TopsterProvider } from './Topster.tsx'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <FavoritesProvider>
      <SelectionProvider>
        <TopsterProvider>
          <App />
        </TopsterProvider>
      </SelectionProvider>
    </FavoritesProvider>
  </StrictMode>,
)
